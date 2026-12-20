from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    DedupOperation,
    DuplicateGroup,
    FileBlob,
    FileRecord,
    GroupType,
    OperationMode,
)
from app.services.similarity import compute_similarity, version_rank


def _normalize_mode(mode: str) -> str:
    """Нормализует режим операции: report_only / dry_run -> report_only, link_replace -> link_replace."""
    cleaned = (mode or "").strip().lower()
    if cleaned in {OperationMode.DRY_RUN.value, OperationMode.REPORT_ONLY.value}:
        return OperationMode.REPORT_ONLY.value
    if cleaned == OperationMode.LINK_REPLACE.value:
        return OperationMode.LINK_REPLACE.value
    return OperationMode.REPORT_ONLY.value


def _select_canonical_file(files: List[FileRecord]) -> FileRecord:
    """Выбирает актуальную (эталонную) копию: приоритет у ранга версии, даты и меньшего id."""
    return sorted(
        files,
        key=lambda f: (
            -version_rank(f.version_tag)[0],
            -version_rank(f.version_tag)[1],
            -(f.updated_at.timestamp() if f.updated_at else 0.0),
            f.id,
        ),
    )[0]


def _sync_blob_ref_counts(db: Session) -> None:
    """Пересчитывает ref_count для всех физических блоков CAS по актуальным ссылкам FileRecord."""
    blobs = db.query(FileBlob).all()
    if not blobs:
        return
    counts: Dict[int, int] = defaultdict(int)
    for rec in db.query(FileRecord).filter(FileRecord.blob_id.isnot(None)).all():
        counts[rec.blob_id] += 1
    for blob in blobs:
        blob.ref_count = counts.get(blob.id, 0)


def _blob_path_for(rec: FileRecord, blobs_map: Dict[int, FileBlob]) -> Optional[Path]:
    if not rec.blob_id or rec.blob_id not in blobs_map:
        return None
    blob = blobs_map[rec.blob_id]
    return settings.storage_dir / blob.storage_path


def analyze_project_duplicates(
    db: Session,
    project_id: int,
    similarity_threshold: float = 0.75,
    include_similar: bool = True,
) -> List[DuplicateGroup]:
    """Группирует точные дубликаты (размер + SHA-256) и похожие версии (имя, размер, содержимое)."""
    files = (
        db.query(FileRecord)
        .filter(FileRecord.project_id == project_id)
        .order_by(FileRecord.id.asc())
        .all()
    )
    if not files:
        return []

    for f in files:
        f.duplicate_group_id = None
    db.query(DuplicateGroup).filter(DuplicateGroup.project_id == project_id).delete()
    db.flush()

    created_groups: List[DuplicateGroup] = []
    grouped_file_ids = set()

    by_size_and_hash: Dict[Tuple[int, str], List[FileRecord]] = defaultdict(list)
    for f in files:
        by_size_and_hash[(f.size_bytes, f.sha256_hash)].append(f)

    for _, group_files in by_size_and_hash.items():
        if len(group_files) < 2:
            continue
        canonical = _select_canonical_file(group_files)
        for f in group_files:
            f.is_latest_version = f.id == canonical.id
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

    if include_similar:
        blobs_map = {b.id: b for b in db.query(FileBlob).all()}
        remaining = [f for f in files if f.id not in grouped_file_ids]
        visited = set()
        for i, base in enumerate(remaining):
            if base.id in visited:
                continue
            cluster = [base]
            scores = []
            base_path = _blob_path_for(base, blobs_map)
            for other in remaining[i + 1 :]:
                if other.id in visited or other.extension != base.extension:
                    continue
                other_path = _blob_path_for(other, blobs_map)
                score = compute_similarity(
                    base.filename,
                    other.filename,
                    size_a=base.size_bytes,
                    size_b=other.size_bytes,
                    path_a=base_path,
                    path_b=other_path,
                    extension=base.extension,
                )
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
            reclaimable_preview = sum(f.size_bytes for f in cluster if f.id != canonical.id)
            grp = DuplicateGroup(
                project_id=project_id,
                group_type=GroupType.SIMILAR.value,
                similarity_score=round(min(scores), 4) if scores else similarity_threshold,
                reclaimable_bytes=reclaimable_preview,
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
    mode: str = OperationMode.REPORT_ONLY.value,
    include_similar: bool = False,
) -> DedupOperation:
    """Выполняет расчёт отчёта (report_only) или замену дубликатов ссылками (link_replace) со снимком."""
    normalized_mode = _normalize_mode(mode)
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == project_id, DuplicateGroup.group_type == GroupType.EXACT.value)
        .order_by(DuplicateGroup.id.asc())
        .all()
    )

    snapshot: List[Dict[str, Any]] = []
    saved_bytes = 0
    duplicates_count = 0
    processed_count = 0

    for grp in groups:
        grp_files = (
            db.query(FileRecord)
            .filter(FileRecord.duplicate_group_id == grp.id)
            .order_by(FileRecord.id.asc())
            .all()
        )
        if len(grp_files) < 2:
            continue
        canonical = _select_canonical_file(grp_files)
        canonical_blob = (
            db.query(FileBlob).filter(FileBlob.sha256_hash == canonical.sha256_hash).first()
            if canonical.sha256_hash
            else None
        )
        target_blob_id = canonical_blob.id if canonical_blob else canonical.blob_id

        for f in grp_files:
            processed_count += 1
            if f.id == canonical.id:
                continue
            duplicates_count += 1
            saved_bytes += f.size_bytes
            if normalized_mode == OperationMode.LINK_REPLACE.value:
                snapshot.append(
                    {
                        "file_id": f.id,
                        "blob_id": f.blob_id,
                        "is_deduplicated": f.is_deduplicated,
                        "group_id": grp.id,
                        "group_status": grp.status,
                    }
                )
                f.blob_id = target_blob_id
                f.is_deduplicated = True
                grp.status = "deduplicated"

    if normalized_mode == OperationMode.LINK_REPLACE.value:
        _sync_blob_ref_counts(db)

    op = DedupOperation(
        project_id=project_id,
        executed_by=user_id,
        mode=normalized_mode,
        processed_files=processed_count,
        duplicates_found=duplicates_count,
        saved_bytes=saved_bytes if normalized_mode == OperationMode.LINK_REPLACE.value else 0,
        status="completed",
        snapshot_json=json.dumps(snapshot, ensure_ascii=False) if snapshot else None,
    )
    db.add(op)
    db.commit()
    db.refresh(op)
    return op


def rollback_operation(db: Session, operation_id: int) -> bool:
    """Откатывает операцию link_replace по JSON-снимку и пересчитывает ref_count."""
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

    _sync_blob_ref_counts(db)
    op.status = "rolled_back"
    db.commit()
    return True
