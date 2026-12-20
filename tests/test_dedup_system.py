from app.models import Project, FileBlob, FileRecord, User
from app.services.hashing import compute_sha256_bytes
from app.services.similarity import extract_base_name_and_version, compute_combined_similarity
from app.services.storage_service import ingest_file_bytes
from app.services.dedup_engine import analyze_project_duplicates, execute_deduplication, rollback_operation
from app.services.reports import build_project_metrics
from app.core.security import create_session_token, hash_password


def test_sha256_and_blob_ref_counting(db_session):
    proj = db_session.query(Project).first()
    data = b"Identical CAD blueprint content block 2026"
    f1 = ingest_file_bytes(db_session, proj, "drawing_a.dxf", data, "dir1/drawing_a.dxf")
    f2 = ingest_file_bytes(db_session, proj, "drawing_b.dxf", data, "dir2/drawing_b.dxf")
    assert f1.sha256_hash == compute_sha256_bytes(data)
    assert f1.blob_id == f2.blob_id
    blob = db_session.query(FileBlob).filter(FileBlob.id == f1.blob_id).first()
    assert blob.ref_count == 2


def test_version_extraction_and_similarity():
    base1, tag1, rank1 = extract_base_name_and_version("Смета_объекта_v1.csv")
    base2, tag2, rank2 = extract_base_name_and_version("Смета_объекта_v2.csv")
    assert base1 == base2
    assert rank2 > rank1
    t1 = "Раздел АР пояснительная записка версия 1.0 объект жилой дом".encode("utf-8")
    t2 = "Раздел АР пояснительная записка версия 2.0 объект жилой дом корпус 1".encode("utf-8")
    sim = compute_combined_similarity("doc_v1.txt", t1, "doc_v2.txt", t2)
    assert 0.65 <= sim < 1.0


def test_exact_and_similar_grouping_and_rollback(db_session):
    proj = db_session.query(Project).filter(Project.code == "PRJ-ROD-01").first()
    content_exact = b"Exact file payload " * 50
    ingest_file_bytes(db_session, proj, "spec_v1.txt", content_exact, "a/spec_v1.txt")
    ingest_file_bytes(db_session, proj, "spec_v2.txt", content_exact, "b/spec_v2.txt")

    res = analyze_project_duplicates(db_session, proj.id, similarity_threshold=0.75, include_similar=True)
    assert res["exact_groups"] >= 1
    assert res["reclaimable_bytes"] >= len(content_exact)

    op = execute_deduplication(db_session, proj.id, user_id=1, mode="link_replace")
    assert op.saved_bytes >= len(content_exact)
    assert op.status == "completed"

    rb = rollback_operation(db_session, op.id)
    assert rb.status == "rolled_back"
    dedup_count = db_session.query(FileRecord).filter(
        FileRecord.project_id == proj.id, FileRecord.is_deduplicated.is_(True)
    ).count()
    assert dedup_count == 0


def test_admin_can_delete_user_and_metrics_work(client, db_session):
    admin = db_session.query(User).filter(User.username == "admin").first()
    temp_u = User(
        username="temp_user",
        full_name="Временный сотрудник",
        password_hash=hash_password("temp123"),
        role="employee",
    )
    db_session.add(temp_u)
    db_session.commit()
    target_id = temp_u.id

    token = create_session_token(admin.id)
    client.cookies.set("session_token", token)
    resp = client.post(f"/admin/users/{target_id}/delete", follow_redirects=False)
    assert resp.status_code == 302
    assert db_session.query(User).filter(User.id == target_id).first() is None

    proj = db_session.query(Project).first()
    metrics = build_project_metrics(db_session, proj.id)
    assert metrics["total_files"] >= 8
