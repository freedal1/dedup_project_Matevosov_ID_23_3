from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator, List, Optional

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal, get_db, init_db
from app.core.security import create_session_token, get_current_user, hash_password, verify_password
from app.models import DedupOperation, DuplicateGroup, FileBlob, FileRecord, Project, User, UserRole
from app.services.dedup_engine import (
    analyze_project_duplicates,
    execute_deduplication,
    rollback_operation,
)
from app.services.storage_service import save_uploaded_files, scan_directory_into_project


def _seed_defaults(db: Session) -> None:
    if not db.query(User).first():
        db.add_all(
            [
                User(username="admin", full_name="Администратор системы", password_hash=hash_password("admin123"), role=UserRole.ADMIN.value),
                User(username="analyst", full_name="Аналитик данных", password_hash=hash_password("analyst123"), role=UserRole.ANALYST.value),
                User(username="employee", full_name="Сотрудник проектного отдела", password_hash=hash_password("employee123"), role=UserRole.EMPLOYEE.value),
            ]
        )
        db.commit()
    if not db.query(Project).first():
        db.add(
            Project(
                code="PRJ-ROD-01",
                name="ЖК «Родина Переделкино»",
                storage_dir="storage/projects/PRJ-ROD-01",
            )
        )
        db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    db = SessionLocal()
    try:
        _seed_defaults(db)
    finally:
        db.close()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
templates = Jinja2Templates(directory=str(settings.templates_dir))


def _ctx(request: Request, db: Session, active_page: str, **kwargs):
    return {
        "current_user": get_current_user(request, db),
        "active_page": active_page,
        "message": kwargs.pop("message", None),
        "error": kwargs.pop("error", None),
        **kwargs,
    }


@app.get("/health")
def healthcheck() -> dict[str, str]:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": settings.db_path.name}
    finally:
        db.close()


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": error})


@app.post("/login")
def login_submit(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not verify_password(password, user.password_hash):
        return RedirectResponse(url="/login?error=Неверный+логин+или+пароль", status_code=302)
    resp = RedirectResponse(url="/", status_code=302)
    resp.set_cookie(settings.session_cookie_name, create_session_token(user.username), httponly=True)
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse(url="/login", status_code=302)
    resp.delete_cookie(settings.session_cookie_name)
    return resp


@app.get("/", response_class=HTMLResponse)
def dashboard_page(request: Request, db: Session = Depends(get_db)):
    projects_count = db.query(Project).count()
    files_count = db.query(FileRecord).count()
    blobs_count = db.query(FileBlob).count()
    saved_bytes = sum(op.saved_bytes for op in db.query(DedupOperation).filter(DedupOperation.status == "completed").all())
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context=_ctx(
            request,
            db,
            "dashboard",
            projects_count=projects_count,
            files_count=files_count,
            blobs_count=blobs_count,
            saved_kb=round(saved_bytes / 1024, 2),
        ),
    )


@app.get("/storage", response_class=HTMLResponse)
def storage_page(
    request: Request,
    project_id: Optional[int] = None,
    q: str = "",
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = db.query(Project).filter(Project.id == project_id).first() if project_id else (projects[0] if projects else None)
    blob_refs = {b.id: b.ref_count for b in db.query(FileBlob).all()}
    files = []
    if selected:
        query = db.query(FileRecord).filter(FileRecord.project_id == selected.id)
        if q.strip():
            query = query.filter(FileRecord.filename.ilike(f"%{q.strip()}%"))
        files = query.order_by(FileRecord.id.asc()).all()
    return templates.TemplateResponse(
        request=request,
        name="storage.html",
        context=_ctx(request, db, "storage", projects=projects, selected_project=selected, files=files, blob_refs=blob_refs, q=q),
    )


@app.get("/upload", response_class=HTMLResponse)
def upload_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = db.query(Project).filter(Project.id == project_id).first() if project_id else (projects[0] if projects else None)
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context=_ctx(request, db, "upload", projects=projects, selected_project=selected, message=message, error=error),
    )


@app.post("/upload/files")
async def upload_files_submit(
    project_id: int = Form(...),
    section_name: str = Form("Раздел_АР"),
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        return RedirectResponse(url="/upload?error=Проект+не+найден", status_code=302)
    stats = await save_uploaded_files(db, proj, section_name, files)
    msg = f"Загружено: {stats['saved_count']} (новых блоков CAS: {stats['new_blobs']}, повторно: {stats['reused_blobs']})"
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


@app.post("/upload/scan")
def upload_scan_submit(project_id: int = Form(...), folder_path: str = Form(""), db: Session = Depends(get_db)):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        return RedirectResponse(url="/upload?error=Проект+не+найден", status_code=302)
    raw = folder_path.strip()
    target = (settings.base_dir / raw) if raw else settings.demo_files_dir
    if not target.exists():
        return RedirectResponse(url=f"/upload?project_id={proj.id}&error=Каталог+не+найден", status_code=302)
    stats = scan_directory_into_project(db, proj, target)
    msg = f"Просканировано: {stats['scanned_count']} (новых блоков: {stats['new_blobs']}, дубликатов: {stats['reused_blobs']})"
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


def _load_groups_payload(db: Session, project: Optional[Project]):
    blob_refs = {b.id: b.ref_count for b in db.query(FileBlob).all()}
    groups_payload = []
    reclaimable_total = 0
    if project:
        groups = db.query(DuplicateGroup).filter(DuplicateGroup.project_id == project.id).order_by(DuplicateGroup.id.asc()).all()
        for g in groups:
            reclaimable_total += g.reclaimable_bytes
            g_files = db.query(FileRecord).filter(FileRecord.duplicate_group_id == g.id).order_by(FileRecord.id.asc()).all()
            groups_payload.append({"group": g, "files": g_files, "blob_refs": blob_refs})
    return groups_payload, reclaimable_total


@app.get("/duplicates", response_class=HTMLResponse)
def duplicates_page(
    request: Request,
    project_id: Optional[int] = None,
    similarity_threshold: float = 0.75,
    message: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = db.query(Project).filter(Project.id == project_id).first() if project_id else (projects[0] if projects else None)
    groups_payload, _ = _load_groups_payload(db, selected)
    return templates.TemplateResponse(
        request=request,
        name="duplicates.html",
        context=_ctx(
            request,
            db,
            "duplicates",
            projects=projects,
            selected_project=selected,
            groups=groups_payload,
            similarity_threshold=similarity_threshold,
            message=message,
        ),
    )


@app.post("/duplicates/analyze")
def duplicates_analyze_submit(
    project_id: int = Form(...),
    similarity_threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    groups = analyze_project_duplicates(db, project_id, similarity_threshold, include_similar is not None)
    msg = f"Найдено групп: {len(groups)}"
    return RedirectResponse(url=f"/duplicates?project_id={project_id}&similarity_threshold={similarity_threshold}&message={msg}", status_code=302)


@app.get("/deduplicate", response_class=HTMLResponse)
def deduplicate_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = db.query(Project).filter(Project.id == project_id).first() if project_id else (projects[0] if projects else None)
    groups_payload, reclaimable_total = _load_groups_payload(db, selected)
    return templates.TemplateResponse(
        request=request,
        name="deduplicate.html",
        context=_ctx(
            request,
            db,
            "deduplicate",
            projects=projects,
            selected_project=selected,
            groups=groups_payload,
            reclaimable_kb=round(reclaimable_total / 1024, 2),
            message=message,
        ),
    )


@app.post("/deduplicate/execute")
def deduplicate_execute_submit(
    request: Request,
    project_id: int = Form(...),
    mode: str = Form("report_only"),
    similarity_threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    analyze_project_duplicates(db, project_id, similarity_threshold, include_similar is not None)
    op = execute_deduplication(db, project_id, user.id if user else None, mode, include_similar is not None)
    msg = f"Операция #{op.id} выполнена ({op.mode}). Сэкономлено: {round(op.saved_bytes / 1024, 2)} КБ"
    return RedirectResponse(url=f"/operations?project_id={project_id}&message={msg}", status_code=302)


@app.get("/report", response_class=HTMLResponse)
def report_page(request: Request, db: Session = Depends(get_db)):
    files = db.query(FileRecord).all()
    blobs = db.query(FileBlob).all()
    logical_bytes = sum(f.size_bytes for f in files)
    physical_bytes = sum(b.size_bytes for b in blobs)
    saved_bytes = max(0, logical_bytes - physical_bytes)
    ratio_pct = round((saved_bytes / logical_bytes) * 100, 1) if logical_bytes else 0.0

    project_stats = []
    for p in db.query(Project).order_by(Project.id.asc()).all():
        p_files = db.query(FileRecord).filter(FileRecord.project_id == p.id).count()
        p_groups = db.query(DuplicateGroup).filter(DuplicateGroup.project_id == p.id).all()
        reclaimable = sum(g.reclaimable_bytes for g in p_groups)
        project_stats.append(
            {
                "project": p,
                "files_count": p_files,
                "groups_count": len(p_groups),
                "reclaimable_kb": round(reclaimable / 1024, 2),
            }
        )

    return templates.TemplateResponse(
        request=request,
        name="report.html",
        context=_ctx(
            request,
            db,
            "report",
            logical_kb=round(logical_bytes / 1024, 2),
            physical_kb=round(physical_bytes / 1024, 2),
            saved_kb=round(saved_bytes / 1024, 2),
            ratio_pct=ratio_pct,
            project_stats=project_stats,
        ),
    )


@app.get("/operations", response_class=HTMLResponse)
def operations_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(DedupOperation)
    if project_id:
        query = query.filter(DedupOperation.project_id == project_id)
    operations = query.order_by(DedupOperation.id.desc()).all()
    total_saved = sum(op.saved_bytes for op in operations if op.status == "completed")
    total_duplicates = sum(op.duplicates_found for op in operations)
    return templates.TemplateResponse(
        request=request,
        name="operations.html",
        context=_ctx(
            request,
            db,
            "operations",
            operations=operations,
            total_saved_kb=round(total_saved / 1024, 2),
            total_duplicates=total_duplicates,
            message=message,
            error=error,
        ),
    )


@app.post("/operations/{operation_id}/rollback")
def operation_rollback_submit(operation_id: int, db: Session = Depends(get_db)):
    op = db.query(DedupOperation).filter(DedupOperation.id == operation_id).first()
    ok = rollback_operation(db, operation_id)
    qs = f"?project_id={op.project_id}&" if op else "?"
    if ok:
        return RedirectResponse(url=f"/operations{qs}message=Операция+%23{operation_id}+откачена", status_code=302)
    return RedirectResponse(url=f"/operations{qs}error=Не+удалось+откатить+операцию", status_code=302)


@app.get("/admin", response_class=HTMLResponse)
def admin_page(
    request: Request,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    projects = db.query(Project).order_by(Project.id.asc()).all()
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context=_ctx(request, db, "admin", users=users, projects=projects, message=message, error=error),
    )


@app.post("/admin/projects")
def admin_create_project(code: str = Form(...), name: str = Form(...), db: Session = Depends(get_db)):
    clean_code = code.strip().upper()
    if db.query(Project).filter(Project.code == clean_code).first():
        return RedirectResponse(url="/admin?error=Проект+с+таким+кодом+уже+существует", status_code=302)
    db.add(Project(code=clean_code, name=name.strip(), storage_dir=f"storage/projects/{clean_code}"))
    db.commit()
    return RedirectResponse(url="/admin?message=Проект+создан", status_code=302)
