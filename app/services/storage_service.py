import os
import shutil
from pathlib import Path
from typing import List, Optional
from sqlalchemy.orm import Session

from app.core.config import BLOBS_PATH, PROJECTS_PATH
from app.models import Project, FileRecord, FileBlob, DuplicateGroup
from app.services.hashing import compute_sha256_bytes, compute_sha256_file
from app.services.similarity import extract_base_name_and_version


def get_or_create_blob(db: Session, sha256_hash: str, raw_bytes: bytes, ext: str) -> FileBlob:
    blob = db.query(FileBlob).filter(FileBlob.sha256_hash == sha256_hash).first()
    if blob:
        blob.ref_count += 1
        db.add(blob)
        return blob

    shard_dir = BLOBS_PATH / sha256_hash[:2]
    shard_dir.mkdir(parents=True, exist_ok=True)
    blob_file = shard_dir / f"{sha256_hash}{ext}"
    if not blob_file.exists():
        blob_file.write_bytes(raw_bytes)

    blob = FileBlob(
        sha256_hash=sha256_hash,
        size_bytes=len(raw_bytes),
        blob_path=str(blob_file),
        ref_count=1,
    )
    db.add(blob)
    db.flush()
    return blob


def ingest_file_bytes(
    db: Session,
    project: Project,
    filename: str,
    raw_bytes: bytes,
    logical_subpath: Optional[str] = None,
) -> FileRecord:
    p = Path(filename)
    ext = p.suffix.lower()
    sha256_hash = compute_sha256_bytes(raw_bytes)
    _, ver_tag, _ = extract_base_name_and_version(filename)

    proj_dir = Path(project.storage_dir)
    proj_dir.mkdir(parents=True, exist_ok=True)
    rel_path = logical_subpath or filename
    phys_file = proj_dir / rel_path
    phys_file.parent.mkdir(parents=True, exist_ok=True)
    phys_file.write_bytes(raw_bytes)

    blob = get_or_create_blob(db, sha256_hash, raw_bytes, ext)

    rec = FileRecord(
        project_id=project.id,
        blob_id=blob.id,
        filename=filename,
        logical_path=rel_path,
        physical_path=str(phys_file),
        extension=ext,
        size_bytes=len(raw_bytes),
        sha256_hash=sha256_hash,
        version_tag=ver_tag,
        is_latest_version=True,
        is_deduplicated=False,
    )
    existing_same_hash = (
        db.query(FileRecord)
        .filter(FileRecord.project_id == project.id, FileRecord.sha256_hash == sha256_hash)
        .all()
    )
    for old_rec in existing_same_hash:
        old_rec.is_latest_version = False
        db.add(old_rec)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def scan_directory_into_project(db: Session, project: Project, directory: Path, base_rel_dir: Optional[Path] = None) -> List[FileRecord]:
    imported: List[FileRecord] = []
    if not directory.exists() or not directory.is_dir():
        return imported

    existing_paths = {
        f.logical_path for f in db.query(FileRecord).filter(FileRecord.project_id == project.id).all()
    }
    for root, _, files in os.walk(directory):
        for fname in sorted(files):
            full_path = Path(root) / fname
            rel_root = base_rel_dir if (base_rel_dir and base_rel_dir.exists()) else directory
            rel_path = str(full_path.relative_to(rel_root))
            if rel_path in existing_paths:
                continue
            raw = full_path.read_bytes()
            rec = ingest_file_bytes(db, project, fname, raw, logical_subpath=rel_path)
            imported.append(rec)
    return imported


def delete_file_record(db: Session, project_id: int, file_id: int) -> str:
    """Deletes a file record from the project, decrements blob ref_count, and removes orphan physical/blob files."""
    rec = (
        db.query(FileRecord)
        .filter(FileRecord.id == file_id, FileRecord.project_id == project_id)
        .first()
    )
    if not rec:
        raise ValueError("Файл не найден в выбранном проекте")

    deleted_filename = rec.filename
    blob = rec.blob
    phys_path = Path(rec.physical_path) if rec.physical_path else None

    if phys_path and phys_path.exists():
        try:
            phys_path.unlink()
        except OSError:
            pass

    db.delete(rec)
    db.flush()

    if blob:
        remaining_refs = db.query(FileRecord).filter(FileRecord.blob_id == blob.id).count()
        if remaining_refs <= 0:
            b_path = Path(blob.blob_path) if blob.blob_path else None
            if b_path and b_path.exists():
                try:
                    b_path.unlink()
                except OSError:
                    pass
            db.delete(blob)
        else:
            blob.ref_count = remaining_refs
            db.add(blob)

    db.commit()
    return deleted_filename
