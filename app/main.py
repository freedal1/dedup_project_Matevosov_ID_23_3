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
from app.models import DedupOperation, DuplicateGroup, FileBlob, FileRecord, Project
from app.services.dedup_engine import (
    analyze_project_duplicates,
    execute_deduplication,
    rollback_operation,
)
from app.services.storage_service import save_uploaded_files, scan_directory_into_project


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    db = SessionLocal()
    try:
        if not db.query(Project).first():
            db.add(
                Project(
                    code="PRJ-ROD-01",
                    name="ЖК «Родина Переделкино»",
                    storage_dir="storage/projects/PRJ-ROD-01",
                )
            )
            db.commit()
    finally:
        db.close()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
templates = Jinja2Templates(directory=str(settings.templates_dir))


@app.get("/health")
def healthcheck() -> dict[str, str]:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": settings.db_path.name}
    finally:
        db.close()


@app.get("/")
def root() -> dict[str, str]:
    return {
        "project": settings.app_name,
        "stage": "10.10-26.11 (deduplication modes, saved bytes & rollback)",
        "upload_ui": "/upload",
        "duplicates_ui": "/duplicates",
        "deduplicate_ui": "/deduplicate",
        "operations_ui": "/operations",
    }


@app.get("/upload", response_class=HTMLResponse)
def upload_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = (
        db.query(Project).filter(Project.id == project_id).first()
        if project_id
        else (projects[0] if projects else None)
    )
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context={"projects": projects, "selected_project": selected, "message": message, "error": error},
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
    msg = (
        f"Загружено файлов: {stats['saved_count']} "
        f"(новых блоков CAS: {stats['new_blobs']}, повторно использовано: {stats['reused_blobs']})"
    )
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


@app.post("/upload/scan")
def upload_scan_submit(
    project_id: int = Form(...),
    folder_path: str = Form(""),
    db: Session = Depends(get_db),
):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        return RedirectResponse(url="/upload?error=Проект+не+найден", status_code=302)
    raw = folder_path.strip()
    target = (settings.base_dir / raw) if raw else settings.demo_files_dir
    if not target.exists():
        return RedirectResponse(
            url=f"/upload?project_id={proj.id}&error=Каталог+не+найден:+{target.name}",
            status_code=302,
        )
    stats = scan_directory_into_project(db, proj, target)
    msg = (
        f"Просканировано файлов: {stats['scanned_count']} "
        f"(новых блоков CAS: {stats['new_blobs']}, дубликатов по SHA-256: {stats['reused_blobs']})"
    )
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


def _load_groups_payload(db: Session, project: Optional[Project]):
    blobs = db.query(FileBlob).order_by(FileBlob.id.asc()).all()
    blob_refs = {b.id: b.ref_count for b in blobs}
    groups_payload = []
    reclaimable_total = 0
    if project:
        groups = (
            db.query(DuplicateGroup)
            .filter(DuplicateGroup.project_id == project.id)
            .order_by(DuplicateGroup.id.asc())
            .all()
        )
        for g in groups:
            reclaimable_total += g.reclaimable_bytes
            g_files = (
                db.query(FileRecord)
                .filter(FileRecord.duplicate_group_id == g.id)
                .order_by(FileRecord.id.asc())
                .all()
            )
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
    selected = (
        db.query(Project).filter(Project.id == project_id).first()
        if project_id
        else (projects[0] if projects else None)
    )
    groups_payload, _ = _load_groups_payload(db, selected)
    return templates.TemplateResponse(
        request=request,
        name="duplicates.html",
        context={
            "projects": projects,
            "selected_project": selected,
            "groups": groups_payload,
            "similarity_threshold": similarity_threshold,
            "message": message,
        },
    )


@app.post("/duplicates/analyze")
def duplicates_analyze_submit(
    project_id: int = Form(...),
    similarity_threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    groups = analyze_project_duplicates(
        db,
        project_id=project_id,
        similarity_threshold=similarity_threshold,
        include_similar=(include_similar is not None),
    )
    msg = f"Найдено групп (точных и похожих): {len(groups)}"
    return RedirectResponse(
        url=f"/duplicates?project_id={project_id}&similarity_threshold={similarity_threshold}&message={msg}",
        status_code=302,
    )


@app.get("/deduplicate", response_class=HTMLResponse)
def deduplicate_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = (
        db.query(Project).filter(Project.id == project_id).first()
        if project_id
        else (projects[0] if projects else None)
    )
    groups_payload, reclaimable_total = _load_groups_payload(db, selected)
    return templates.TemplateResponse(
        request=request,
        name="deduplicate.html",
        context={
            "projects": projects,
            "selected_project": selected,
            "groups": groups_payload,
            "reclaimable_kb": round(reclaimable_total / 1024, 2),
            "message": message,
        },
    )


@app.post("/deduplicate/execute")
def deduplicate_execute_submit(
    project_id: int = Form(...),
    mode: str = Form("report_only"),
    similarity_threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    analyze_project_duplicates(
        db,
        project_id=project_id,
        similarity_threshold=similarity_threshold,
        include_similar=(include_similar is not None),
    )
    op = execute_deduplication(
        db,
        project_id=project_id,
        user_id=None,
        mode=mode,
        include_similar=(include_similar is not None),
    )
    saved_kb = round(op.saved_bytes / 1024, 2)
    msg = f"Операция #{op.id} выполнена ({op.mode}). Сэкономлено: {saved_kb} КБ"
    return RedirectResponse(
        url=f"/operations?project_id={project_id}&message={msg}",
        status_code=302,
    )


@app.get("/operations", response_class=HTMLResponse)
def operations_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    selected = (
        db.query(Project).filter(Project.id == project_id).first()
        if project_id
        else (projects[0] if projects else None)
    )
    query = db.query(DedupOperation)
    if selected:
        query = query.filter(DedupOperation.project_id == selected.id)
    operations = query.order_by(DedupOperation.id.desc()).all()

    total_saved = sum(op.saved_bytes for op in operations if op.status == "completed")
    total_duplicates = sum(op.duplicates_found for op in operations)
    return templates.TemplateResponse(
        request=request,
        name="operations.html",
        context={
            "projects": projects,
            "selected_project": selected,
            "operations": operations,
            "total_saved_kb": round(total_saved / 1024, 2),
            "total_duplicates": total_duplicates,
            "message": message,
            "error": error,
        },
    )


@app.post("/operations/{operation_id}/rollback")
def operation_rollback_submit(
    operation_id: int,
    db: Session = Depends(get_db),
):
    op = db.query(DedupOperation).filter(DedupOperation.id == operation_id).first()
    ok = rollback_operation(db, operation_id)
    project_qs = f"?project_id={op.project_id}&" if op else "?"
    if ok:
        return RedirectResponse(url=f"/operations{project_qs}message=Операция+%23{operation_id}+откачена", status_code=302)
    return RedirectResponse(url=f"/operations{project_qs}error=Не+удалось+откатить+операцию+%23{operation_id}", status_code=302)
