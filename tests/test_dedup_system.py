from __future__ import annotations

import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password, verify_password
from app.models import Base, FileBlob, FileRecord, Project, User, UserRole
from app.services.dedup_engine import (
    analyze_project_duplicates,
    execute_deduplication,
    rollback_operation,
)
from app.services.hashing import compute_sha256_bytes
from app.services.similarity import compute_similarity, extract_version_tag
from app.services.storage_service import scan_directory_into_project, store_file_bytes


def _make_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    return SessionLocal()


def test_password_hashing():
    hashed = hash_password("secret123")
    assert verify_password("secret123", hashed)
    assert not verify_password("wrong", hashed)


def test_version_and_similarity():
    assert extract_version_tag("План_этажа_v2.txt") == "v2"
    score = compute_similarity("План_этажа_v1.txt", "План_этажа_v2.txt", size_a=100, size_b=105, extension=".txt")
    assert score >= 0.75


def test_exact_dedup_link_replace_and_rollback():
    db = _make_session()
    try:
        user = User(username="admin", full_name="Admin", password_hash=hash_password("admin123"), role=UserRole.ADMIN.value)
        db.add(user)
        db.flush()
        proj = Project(code="PRJ-TEST", name="Test Project", storage_dir="storage/projects/PRJ-TEST", owner_id=user.id)
        db.add(proj)
        db.commit()

        with tempfile.TemporaryDirectory() as tmpdir:
            blobs_dir = Path(tmpdir) / "blobs"
            payload = b"CAD blueprint content v1" * 20
            r1, new1 = store_file_bytes(db, proj, "blueprint_v1.txt", "АР/blueprint_v1.txt", payload, blobs_dir=blobs_dir)
            r2, new2 = store_file_bytes(db, proj, "blueprint_v1_copy.txt", "АР/copy/blueprint_v1_copy.txt", payload, blobs_dir=blobs_dir)
            assert new1 is True
            assert new2 is False
            assert r1.sha256_hash == compute_sha256_bytes(payload)

            blob = db.query(FileBlob).filter(FileBlob.sha256_hash == r1.sha256_hash).first()
            assert blob is not None
            assert blob.ref_count == 2

            groups = analyze_project_duplicates(db, proj.id, include_similar=False)
            assert len(groups) == 1
            assert groups[0].reclaimable_bytes == len(payload)

            report_op = execute_deduplication(db, proj.id, user.id, mode="report_only")
            assert report_op.saved_bytes == 0

            replace_op = execute_deduplication(db, proj.id, user.id, mode="link_replace")
            assert replace_op.saved_bytes == len(payload)
            db.refresh(r2)
            assert r2.is_deduplicated is True

            assert rollback_operation(db, replace_op.id) is True
            db.refresh(r2)
            assert r2.is_deduplicated is False
    finally:
        db.close()


def test_directory_scan():
    db = _make_session()
    try:
        proj = Project(code="PRJ-SCAN", name="Scan Project", storage_dir="storage/projects/PRJ-SCAN")
        db.add(proj)
        db.commit()

        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            demo = base / "demo"
            blobs = base / "blobs"
            demo.mkdir()
            (demo / "spec_v1.txt").write_text("Specification v1", encoding="utf-8")
            (demo / "spec_v2.txt").write_text("Specification v2", encoding="utf-8")

            stats = scan_directory_into_project(db, proj, demo, blobs_dir=blobs)
            assert stats["scanned_count"] == 2
            assert db.query(FileRecord).filter(FileRecord.project_id == proj.id).count() == 2
    finally:
        db.close()
