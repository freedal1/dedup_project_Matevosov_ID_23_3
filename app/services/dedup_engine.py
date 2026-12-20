from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import (
    DedupOperation,
    DuplicateGroup,
    FileRecord,
    GroupType,
    OperationMode,
)
from app.services.similarity import compute_similarity, version_rank


def _select_canonical_file(files: List[FileRecord]) -> FileRecord:
    """Выбирает эталонную копию: приоритет у is_latest_version, затем ранг версии и меньший id."""
    return sorted(
        files,
        key=lambda f: (
            0 if f.is_latest_version else 1,
            -version_rank(f.version_tag)[0],
            -version_rank(f.version_tag)[1],
            f.id,
        ),
    )[0]


def analyze_project_duplicates(
    db: Session,
    project_id: int,
    similarity_threshold: float = 0.75,
    include_similar: bool = True,
) -> List[DuplicateGroup]:
    """Группирует точные копии (SHA-256) и похожие версии файлов внутри проекта."""
    files = (
        db.query(FileRecord)
        .filter(FileRecord.project_id == project_id)
        .order_by(FileRecord.id.asc())
        .all()
    )
    if not files:
        return []

    # Очищаем предыдущие необработанные группы перед пересчётом
    db.query(DuplicateGroup).filter(DuplicateGroup.project_id == project_id).delete()
    db.flush()

    created_groups: List[DuplicateGroup] = []
    grouped_file_ids = set()

    # 1. Точные дубликаты по SHA-256
    by_hash: Dict[str, List[FileRecord]] = defaultdict(list)
    for f in files:
        by_hash[f.sha256_hash].append(f)

    for _, group_files in by_hash.items():
        if len(group_files) < 2:
            continue
        canonical = _select_canonical_file(group_files)
        reclaimable = sum(f.size_bytes for f in group_files if f.id != canonical.id)
        grp = DuplicateGroup(
            project_id=project_id,
            group_type=GroupType.EXACT.value,
            similarity_score=1.0,
            reclaimable_bytes=reclaimable,
            status="detected",
        )
        db.add(grp)
        db.flush()
        for f in group_files:
            f.duplicate_group_id = grp.id
            grouped_file_ids.add(f.id)
        created_groups.append(grp)

    # 2. Похожие редакции по нормализованному имени
    if include_similar:
        remaining = [f for f in files if f.id not in grouped_file_ids]
        visited = set()
        for i, base in enumerate(remaining):
            if base.id in visited:
                continue
            cluster = [base]
            scores = []
            for other in remaining[i + 1 :]:
                if other.id in visited or other.extension != base.extension:
                    continue
                score = compute_similarity(base.filename, other.filename)
                if score >= similarity_threshold:
                    cluster.append(other)
                    scores.append(score)
            if len(cluster) < 2:
                continue
            for f in cluster:
                visited.add(f.id)
            canonical = _select_canonical_file(cluster)
            for f in cluster:
                f.is_latest_version = f.id == canonical.id
            grp = DuplicateGroup(
                project_id=project_id,
                group_type=GroupType.SIMILAR.value,
                similarity_score=round(min(scores), 4) if scores else similarity_threshold,
                reclaimable_bytes=0,  # версии не заменяются ссылками автоматически
                status="detected",
            )
            db.add(grp)
            db.flush()
            for f in cluster:
                f.duplicate_group_id = grp.id
            created_groups.append(grp)

    db.commit()
    return created_groups


def execute_deduplication(
    db: Session,
    project_id: int,
    user_id: Optional[int],
    mode: str = OperationMode.DRY_RUN.value,
    include_similar: bool = True,
) -> DedupOperation:
    """Выполняет расчёт (dry_run) или замену точных дубликатов ссылками (link_replace) со снимком."""
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == project_id)
        .order_by(DuplicateGroup.id.asc())
        .all()
    )
    exact_groups = [g for g in groups if g.group_type == GroupType.EXACT.value]
    if not include_similar:
        groups = exact_groups

    snapshot: List[Dict[str, Any]] = []
    saved_bytes = 0
    duplicates_count = 0
    processed_count = 0

    for grp in exact_groups:
        grp_files = (
            db.query(FileRecord)
            .filter(FileRecord.duplicate_group_id == grp.id)
            .order_by(FileRecord.id.asc())
            .all()
        )
        if len(grp_files) < 2:
            continue
        canonical = _select_canonical_file(grp_files)
        for f in grp_files:
            processed_count += 1
            if f.id == canonical.id:
                continue
            duplicates_count += 1
            saved_bytes += f.size_bytes
            if mode == OperationMode.LINK_REPLACE.value:
                snapshot.append(
                    {
                        "file_id": f.id,
                        "blob_id": f.blob_id,
                        "is_deduplicated": f.is_deduplicated,
                        "group_id": grp.id,
                        "group_status": grp.status,
                    }
                )
                f.blob_id = canonical.blob_id
                f.is_deduplicated = True
                grp.status = "deduplicated"

    op = DedupOperation(
        project_id=project_id,
        executed_by=user_id,
        mode=mode,
        processed_files=processed_count,
        duplicates_found=duplicates_count,
        saved_bytes=saved_bytes if mode == OperationMode.LINK_REPLACE.value else 0,
        status="completed",
        snapshot_json=json.dumps(snapshot, ensure_ascii=False) if snapshot else None,
    )
    db.add(op)
    db.commit()
    db.refresh(op)
    return op


def rollback_operation(db: Session, operation_id: int) -> bool:
    """Откатывает операцию link_replace по сохранённому JSON-снимку."""
    op = db.query(DedupOperation).filter(DedupOperation.id == operation_id).first()
    if not op or not op.snapshot_json or op.status == "rolled_back":
        return False

    items: List[Dict[str, Any]] = json.loads(op.snapshot_json)
    for item in items:
        f = db.query(FileRecord).filter(FileRecord.id == item["file_id"]).first()
        if f:
            f.blob_id = item.get("blob_id")
            f.is_deduplicated = bool(item.get("is_deduplicated", False))
        grp = db.query(DuplicateGroup).filter(DuplicateGroup.id == item["group_id"]).first()
        if grp:
            grp.status = item.get("group_status", "detected")

    op.status = "rolled_back"
    db.commit()
    return True
