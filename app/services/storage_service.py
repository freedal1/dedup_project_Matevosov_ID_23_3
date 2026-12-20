from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import FileBlob, FileRecord, Project
from app.services.hashing import blob_absolute_path, blob_relative_path, compute_sha256_bytes
from app.services.similarity import extract_version_tag


def _get_or_create_blob(
    db: Session,
    sha256_hash: str,
    data: bytes,
    blobs_dir: Optional[Path] = None,
) -> Tuple[FileBlob, bool]:
    """Возвращает существующий блок (увеличивая ref_count) либо записывает новый в CAS."""
    target_blobs_dir = blobs_dir or settings.blobs_dir
    blob = db.query(FileBlob).filter(FileBlob.sha256_hash == sha256_hash).first()
    if blob:
        blob.ref_count += 1
        db.flush()
        return blob, False

    abs_path = blob_absolute_path(target_blobs_dir, sha256_hash)
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    if not abs_path.exists():
        abs_path.write_bytes(data)

    blob = FileBlob(
        sha256_hash=sha256_hash,
        size_bytes=len(data),
        storage_path=blob_relative_path(sha256_hash),
        ref_count=1,
    )
    db.add(blob)
    db.flush()
    return blob, True


def store_file_bytes(
    db: Session,
    project: Project,
    filename: str,
    logical_path: str,
    data: bytes,
    blobs_dir: Optional[Path] = None,
) -> Tuple[FileRecord, bool]:
    """Индексирует файл в проекте с расчётом SHA-256, учётом версии и CAS-блока."""
    sha256_hash = compute_sha256_bytes(data)
    _, ext = os.path.splitext(filename)
    version_tag = extract_version_tag(filename)

    blob, is_new_blob = _get_or_create_blob(db, sha256_hash, data, blobs_dir=blobs_dir)

    record = FileRecord(
        project_id=project.id,
        blob_id=blob.id,
        filename=filename,
        logical_path=logical_path,
        extension=ext.lower(),
        size_bytes=len(data),
        sha256_hash=sha256_hash,
        version_tag=version_tag,
        is_latest_version=True,
        is_deduplicated=False,
        updated_at=datetime.utcnow(),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, is_new_blob


async def save_uploaded_files(
    db: Session,
    project: Project,
    section_name: str,
    files: List[UploadFile],
    blobs_dir: Optional[Path] = None,
) -> dict:
    """Сохраняет список файлов, загруженных через веб-форму."""
    clean_section = section_name.strip().strip("/\\") or "Общий_раздел"
    saved_records: List[FileRecord] = []
    new_blobs = 0
    for upload in files:
        if not upload.filename:
            continue
        data = await upload.read()
        if not data:
            continue
        logical_path = f"{clean_section}/{upload.filename}"
        rec, is_new = store_file_bytes(
            db=db,
            project=project,
            filename=upload.filename,
            logical_path=logical_path,
            data=data,
            blobs_dir=blobs_dir,
        )
        saved_records.append(rec)
        if is_new:
            new_blobs += 1
    return {
        "saved_count": len(saved_records),
        "new_blobs": new_blobs,
        "reused_blobs": len(saved_records) - new_blobs,
    }


def scan_directory_into_project(
    db: Session,
    project: Project,
    target_dir: Path,
    blobs_dir: Optional[Path] = None,
) -> dict:
    """Рекурсивно сканирует каталог и индексирует найденные файлы в проект."""
    if not target_dir.exists() or not target_dir.is_dir():
        return {"scanned_count": 0, "new_blobs": 0, "reused_blobs": 0}

    scanned = 0
    new_blobs = 0
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        data = path.read_bytes()
        rel_path = path.relative_to(target_dir).as_posix()
        _, is_new = store_file_bytes(
            db=db,
            project=project,
            filename=path.name,
            logical_path=rel_path,
            data=data,
            blobs_dir=blobs_dir,
        )
        scanned += 1
        if is_new:
            new_blobs += 1

    return {
        "scanned_count": scanned,
        "new_blobs": new_blobs,
        "reused_blobs": scanned - new_blobs,
    }
