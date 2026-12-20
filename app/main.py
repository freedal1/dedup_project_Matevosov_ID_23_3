from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, List, Optional

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal, get_db, init_db
from app.models import Project
from app.services.storage_service import save_uploaded_files, scan_directory_into_project


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    db = SessionLocal()
    try:
        # Создаём базовый проект по умолчанию, если таблица пустая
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


app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
)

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
        "stage": "10.10-05.11 (design + setup + file upload & SHA-256)",
        "upload_ui": "/upload",
        "docs": "/docs",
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
        context={
            "projects": projects,
            "selected_project": selected,
            "message": message,
            "error": error,
        },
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
