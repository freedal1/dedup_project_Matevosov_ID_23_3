import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from app.models import Project, FileRecord, FileBlob, DuplicateGroup, DedupOperation
from app.services.similarity import (
    compute_combined_similarity,
    extract_base_name_and_version,
)


def _refresh_latest_flags(db: Session, files: List[FileRecord]) -> Optional[int]:
    if not files:
        return None
    ranked = sorted(
        files,
        key=lambda f: (extract_base_name_and_version(f.filename)[2], f.id),
        reverse=True,
    )
    latest_id = ranked[0].id
    for f in files:
        f.is_latest_version = (f.id == latest_id)
        db.add(f)
    return latest_id


def analyze_project_duplicates(
    db: Session,
    project_id: int,
    similarity_threshold: float = 0.75,
    include_similar: bool = True,
) -> Dict:
    """Finds exact duplicates (by size + SHA-256) and similar versions (difflib + MinHash)."""
    files: List[FileRecord] = (
        db.query(FileRecord)
        .filter(FileRecord.project_id == project_id)
        .order_by(FileRecord.id.asc())
        .all()
    )

    # Reset previous un-applied detected groups
    old_groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == project_id, DuplicateGroup.status == "detected")
        .all()
    )
    old_ids = {g.id for g in old_groups}
    for f in files:
        if f.duplicate_group_id in old_ids:
            f.duplicate_group_id = None
            db.add(f)
    for g in old_groups:
        db.delete(g)
    db.flush()

    # Step 1: Exact duplicates grouped by (size_bytes, sha256_hash)
    by_exact: Dict[tuple, List[FileRecord]] = {}
    for f in files:
        if f.is_deduplicated:
            continue
        key = (f.size_bytes, f.sha256_hash)
        by_exact.setdefault(key, []).append(f)

    exact_groups: List[DuplicateGroup] = []
    assigned_file_ids = set()

    for (size_bytes, sha_hash), grp_files in by_exact.items():
        if len(grp_files) > 1:
            latest_id = _refresh_latest_flags(db, grp_files)
            reclaimable = size_bytes * (len(grp_files) - 1)
            dg = DuplicateGroup(
                project_id=project_id,
                group_type="exact",
                group_signature=f"sha256:{sha_hash[:16]}",
                similarity_score=1.0,
                file_count=len(grp_files),
                reclaimable_bytes=reclaimable,
                status="detected",
                latest_file_id=latest_id,
            )
            db.add(dg)
            db.flush()
            for f in grp_files:
                f.duplicate_group_id = dg.id
                assigned_file_ids.add(f.id)
                db.add(f)
            exact_groups.append(dg)

    # Step 2: Similar files / versions among remaining files
    similar_groups: List[DuplicateGroup] = []
    if include_similar:
        candidates = [f for f in files if f.id not in assigned_file_ids and not f.is_deduplicated]
        file_bytes_cache: Dict[int, bytes] = {}
        for f in candidates:
            p = Path(f.physical_path)
            if not p.exists() and f.blob:
                p = Path(f.blob.blob_path)
            file_bytes_cache[f.id] = p.read_bytes() if p.exists() else b""

        visited = set()
        for i, f_a in enumerate(candidates):
            if f_a.id in visited:
                continue
            cluster = [f_a]
            scores = []
            for j in range(i + 1, len(candidates)):
                f_b = candidates[j]
                if f_b.id in visited:
                    continue
                if f_a.sha256_hash == f_b.sha256_hash:
                    continue
                sim = compute_combined_similarity(
                    f_a.filename, file_bytes_cache[f_a.id],
                    f_b.filename, file_bytes_cache[f_b.id],
                )
                if sim >= similarity_threshold:
                    cluster.append(f_b)
                    scores.append(sim)
                    visited.add(f_b.id)
            if len(cluster) > 1:
                visited.add(f_a.id)
                latest_id = _refresh_latest_flags(db, cluster)
                avg_score = round(sum(scores) / len(scores), 4)
                sorted_sizes = sorted([x.size_bytes for x in cluster])
                reclaimable = sum(sorted_sizes[:-1])
                base_name, _, _ = extract_base_name_and_version(f_a.filename)
                dg = DuplicateGroup(
                    project_id=project_id,
                    group_type="similar",
                    group_signature=f"sim:{base_name[:40]}",
                    similarity_score=avg_score,
                    file_count=len(cluster),
                    reclaimable_bytes=reclaimable,
                    status="detected",
                    latest_file_id=latest_id,
                )
                db.add(dg)
                db.flush()
                for f in cluster:
                    f.duplicate_group_id = dg.id
                    db.add(f)
                similar_groups.append(dg)

    db.commit()
    return {
        "project_id": project_id,
        "total_files": len(files),
        "exact_groups": len(exact_groups),
        "similar_groups": len(similar_groups),
        "reclaimable_bytes": sum(g.reclaimable_bytes for g in exact_groups + similar_groups),
    }


def execute_deduplication(
    db: Session,
    project_id: int,
    user_id: Optional[int],
    mode: str = "report_only",
    similarity_threshold: float = 0.75,
    include_similar: bool = True,
) -> DedupOperation:
    """Runs deduplication in report_only or link_replace mode with rollback snapshot."""
    analyze_project_duplicates(
        db,
        project_id=project_id,
        similarity_threshold=similarity_threshold,
        include_similar=include_similar,
    )

    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == project_id, DuplicateGroup.status == "detected")
        .all()
    )
    total_files = db.query(FileRecord).filter(FileRecord.project_id == project_id).count()

    if mode == "report_only":
        reclaimable = sum(g.reclaimable_bytes for g in groups if g.group_type == "exact")
        dup_count = sum(max(0, g.file_count - 1) for g in groups)
        op = DedupOperation(
            project_id=project_id,
            executed_by=user_id,
            mode="report_only",
            similarity_threshold=similarity_threshold,
            processed_files=total_files,
            duplicate_files_found=dup_count,
            saved_bytes=reclaimable,
            status="completed",
            rollback_snapshot=None,
        )
        db.add(op)
        db.commit()
        db.refresh(op)
        return op

    # link_replace mode: replace exact duplicate files with links/references to canonical blob
    snapshot_items = []
    saved_bytes = 0
    dedup_files_count = 0

    for g in groups:
        if g.group_type != "exact":
            continue
        grp_files = (
            db.query(FileRecord)
            .filter(FileRecord.duplicate_group_id == g.id)
            .order_by(FileRecord.id.asc())
            .all()
        )
        if len(grp_files) <= 1:
            continue

        canonical = next((f for f in grp_files if f.id == g.latest_file_id), grp_files[0])
        for f in grp_files:
            if f.id == canonical.id or f.is_deduplicated:
                continue
            phys = Path(f.physical_path)
            blob_path = Path(f.blob.blob_path) if f.blob else None
            snapshot_items.append({
                "file_id": f.id,
                "physical_path": f.physical_path,
                "blob_path": str(blob_path) if blob_path else "",
                "size_bytes": f.size_bytes,
                "group_id": g.id,
            })
            if phys.exists() and blob_path and blob_path.exists():
                phys.unlink()
                try:
                    os.link(blob_path, phys)
                except OSError:
                    # Fallback pointer stub if hardlink crosses filesystems
                    phys.write_text(f"DEDUP_LINK->{blob_path}", encoding="utf-8")

            f.is_deduplicated = True
            saved_bytes += f.size_bytes
            dedup_files_count += 1
            db.add(f)

        g.status = "deduplicated"
        db.add(g)

    op = DedupOperation(
        project_id=project_id,
        executed_by=user_id,
        mode="link_replace",
        similarity_threshold=similarity_threshold,
        processed_files=total_files,
        duplicate_files_found=dedup_files_count,
        saved_bytes=saved_bytes,
        status="completed",
        rollback_snapshot={"items": snapshot_items},
    )
    db.add(op)
    db.commit()
    db.refresh(op)
    return op


def rollback_operation(db: Session, operation_id: int) -> DedupOperation:
    op = db.query(DedupOperation).filter(DedupOperation.id == operation_id).first()
    if not op:
        raise ValueError("Операция не найдена")
    if op.status == "rolled_back":
        return op
    if op.mode != "link_replace" or not op.rollback_snapshot:
        op.status = "rolled_back"
        op.rolled_back_at = datetime.now(timezone.utc)
        db.add(op)
        db.commit()
        db.refresh(op)
        return op

    restored_groups = set()
    for item in op.rollback_snapshot.get("items", []):
        f = db.query(FileRecord).filter(FileRecord.id == item["file_id"]).first()
        phys = Path(item["physical_path"])
        blob_p = Path(item["blob_path"])
        if blob_p.exists():
            if phys.exists():
                phys.unlink()
            phys.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(blob_p, phys)
        if f:
            f.is_deduplicated = False
            db.add(f)
        restored_groups.add(item["group_id"])

    for gid in restored_groups:
        g = db.query(DuplicateGroup).filter(DuplicateGroup.id == gid).first()
        if g:
            g.status = "detected"
            db.add(g)

    op.status = "rolled_back"
    op.rolled_back_at = datetime.now(timezone.utc)
    db.add(op)
    db.commit()
    db.refresh(op)
    return op
