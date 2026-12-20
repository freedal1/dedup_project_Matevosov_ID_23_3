import csv
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Form, File, UploadFile, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import Base, engine, get_db
from app.core.security import (
    verify_password,
    hash_password,
    create_session_token,
    decode_session_token,
)
from app.models import User, Project, FileRecord, FileBlob, DuplicateGroup, DedupOperation
from app.seed import init_demo_data
from app.services.storage_service import ingest_file_bytes, scan_directory_into_project, delete_file_record
from app.services.dedup_engine import (
    analyze_project_duplicates,
    execute_deduplication,
    rollback_operation,
)
from app.services.reports import build_project_metrics, generate_savings_chart
from fastapi.responses import FileResponse, Response
Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = next(get_db())
    try:
        init_demo_data(db)
    finally:
        db.close()
    yield


app = FastAPI(title="ПроектныйАрхив — Система дедупликации данных", lifespan=lifespan)

BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

ROLE_SUBTITLES = {
    "admin": "Рабочее место администратора: управление пользователями, проектами и целостностью хранилища",
    "employee": "Рабочее место сотрудника проектного отдела: загрузка файлов, сканирование разделов и поиск дубликатов",
    "analyst": "Рабочее место руководителя проекта: правила дедупликации, контроль экономии места и журнал операций",
}


def get_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    token = request.cookies.get("session_token")
    if not token:
        return None
    user_id = decode_session_token(token)
    if not user_id:
        return None
    return db.query(User).filter(User.id == user_id).first()


def require_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return user


def require_role(allowed_roles: set[str]):
    def _checker(request: Request, db: Session = Depends(get_db)) -> User:
        user = get_current_user(request, db)
        if not user:
            raise HTTPException(status_code=401, detail="Требуется авторизация")
        if user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Недостаточно прав для выполнения действия")
        return user
    return _checker


def _get_selected_project(db: Session, project_id: Optional[int] = None) -> Optional[Project]:
    if project_id:
        proj = db.query(Project).filter(Project.id == project_id).first()
        if proj:
            return proj
    return db.query(Project).order_by(Project.id.asc()).first()


def _base_ctx(
    request: Request,
    db: Session,
    user: User,
    page_title: str,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
):
    projects = db.query(Project).order_by(Project.id.asc()).all()
    if project_id is None:
        cookie_pid = request.cookies.get("selected_project_id")
        if cookie_pid and cookie_pid.isdigit():
            project_id = int(cookie_pid)
    selected_project = _get_selected_project(db, project_id)
    return {
        "request": request,
        "user": user,
        "projects": projects,
        "selected_project": selected_project,
        "current_project": selected_project,
        "page_title": page_title,
        "page_subtitle": ROLE_SUBTITLES.get(user.role, "Хранилище проектной организации"),
        "message": message,
        "error": error,
    }


@app.middleware("http")
async def remember_selected_project_middleware(request: Request, call_next):
    response = await call_next(request)
    pid = request.query_params.get("project_id")
    if pid and pid.isdigit():
        response.set_cookie(
            key="selected_project_id",
            value=pid,
            httponly=False,
            samesite="lax",
            path="/",
        )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    import traceback
    tb = traceback.format_exc()
    print(tb, flush=True)
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=500, content={"detail": str(exc)})
    return HTMLResponse(
        content=(
            "<div style='font-family:sans-serif;max-width:780px;margin:40px auto;padding:24px;"
            "border:1px solid #f5c2c7;background:#fdecec;color:#991b1b;border-radius:12px;'>"
            "<h2>Временная ошибка обработки запроса</h2>"
            f"<p><strong>Причина:</strong> {exc}</p>"
            "<p><a href='/' style='color:#16423c;font-weight:600;'>Вернуться в хранилище файлов</a></p>"
            "</div>"
        ),
        status_code=500,
    )


@app.get("/api/health")
def healthcheck():
    return {"status": "ok", "service": "dedup_project", "version": "1.3.0"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(
        request,
        "login.html",
        {"request": request, "user": None, "error": None, "page_title": "Вход в систему"},
    )


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "request": request,
                "user": None,
                "error": "Неверный логин или пароль",
                "page_title": "Вход в систему",
            },
            status_code=400,
        )
    resp = RedirectResponse(url="/", status_code=302)
    resp.set_cookie(
        key="session_token",
        value=create_session_token(user.id),
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse(url="/login", status_code=302)
    resp.delete_cookie("session_token", path="/")
    resp.delete_cookie("selected_project_id", path="/")
    return resp


@app.get("/", response_class=HTMLResponse)
def storage_overview(
    request: Request,
    project_id: Optional[int] = None,
    q: str = "",
    ext_filter: str = "all",
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Хранилище файлов проекта", project_id, message, error)
    proj = ctx["selected_project"]
    metrics = build_project_metrics(db, proj.id) if proj else {}

    query = db.query(FileRecord).filter(FileRecord.project_id == proj.id) if proj else db.query(FileRecord).filter(False)
    if q.strip():
        pattern = f"%{q.strip()}%"
        query = query.filter(
            FileRecord.filename.ilike(pattern) | FileRecord.logical_path.ilike(pattern)
        )
    files = query.order_by(FileRecord.id.desc()).all()

    if ext_filter != "all":
        files = [f for f in files if (f.extension or Path(f.filename).suffix).lower() == ext_filter.lower()]

    ctx.update({
        "metrics": metrics,
        "files": files,
        "q": q,
        "ext_filter": ext_filter,
    })
    return templates.TemplateResponse(request, "storage.html", ctx)


@app.post("/files/{file_id}/delete")
def delete_file_submit(
    request: Request,
    file_id: int,
    project_id: int = Form(...),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp
    if user.role not in {"admin", "employee", "analyst"}:
        raise HTTPException(status_code=403, detail="Недостаточно прав для удаления файлов")

    proj = _get_selected_project(db, project_id)
    if not proj:
        return RedirectResponse(url="/?error=Проект+не+найден", status_code=302)

    try:
        deleted_name = delete_file_record(db, proj.id, file_id)
        analyze_project_duplicates(db, project_id=proj.id, similarity_threshold=0.75, include_similar=True)
        return RedirectResponse(
            url=f"/?project_id={proj.id}&message=Файл+{deleted_name}+удалён+из+хранилища",
            status_code=302,
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/?project_id={proj.id}&error={str(exc)}",
            status_code=302,
        )


@app.get("/upload", response_class=HTMLResponse)
def upload_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Загрузка файлов и сканирование", project_id, message, error)
    return templates.TemplateResponse(request, "upload.html", ctx)


@app.post("/upload", response_class=HTMLResponse)
async def upload_files_submit(
    request: Request,
    project_id: int = Form(...),
    subfolder: str = Form("Загрузки"),
    uploaded_files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    require_role({"admin", "employee", "analyst"})(request, db)
    proj = _get_selected_project(db, project_id)
    if not proj:
        return RedirectResponse(url="/upload?error=Проект+не+найден", status_code=302)

    count = 0
    for uf in uploaded_files:
        if not uf.filename:
            continue
        data = await uf.read()
        clean_sub = subfolder.strip().strip("/")
        logical_path = f"{clean_sub}/{uf.filename}" if clean_sub else uf.filename
        ingest_file_bytes(db, proj, uf.filename, data, logical_path)
        count += 1

    analyze_project_duplicates(db, project_id=proj.id, similarity_threshold=0.75, include_similar=True)
    msg = f"Загружено и проиндексировано файлов: {count} в проект {proj.name}"
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


@app.post("/scan-demo", response_class=HTMLResponse)
def scan_demo_submit(
    request: Request,
    project_id: int = Form(...),
    folder_path: str = Form("demo_files"),
    db: Session = Depends(get_db),
):
    require_role({"admin", "employee", "analyst"})(request, db)
    proj = _get_selected_project(db, project_id)
    if not proj:
        return RedirectResponse(url="/upload?error=Проект+не+найден", status_code=302)

    project_demo_map = {
        "PRJ-ROD-01": Path("demo_files/rodina_peredelkino"),
        "PRJ-MICH-02": Path("demo_files/michurinskiy_park"),
        "PRJ-SOL-03": Path("demo_files/solntsevo_park"),
    }
    proj_base_dir = project_demo_map.get(proj.code, Path(proj.storage_dir))
    raw_folder = folder_path.strip().strip("/")

    if not raw_folder or raw_folder == "demo_files":
        target_dir = proj_base_dir
    elif (proj_base_dir / raw_folder).exists() and (proj_base_dir / raw_folder).is_dir():
        target_dir = proj_base_dir / raw_folder
    elif Path(raw_folder).exists() and Path(raw_folder).is_dir() and Path(raw_folder).resolve() != Path("demo_files").resolve():
        target_dir = Path(raw_folder)
    else:
        return RedirectResponse(
            url=f"/upload?project_id={proj.id}&error=Каталог+«{raw_folder}»+не+найден+в+проекте+{proj.name}",
            status_code=302,
        )

    base_rel = proj_base_dir if str(target_dir).startswith(str(proj_base_dir)) else target_dir
    added_records = scan_directory_into_project(db, proj, target_dir, base_rel_dir=base_rel)
    added = len(added_records)
    analyze_project_duplicates(db, project_id=proj.id, similarity_threshold=0.75, include_similar=True)
    msg = f"Сканирование каталога завершено. Добавлено записей: {added}"
    return RedirectResponse(url=f"/upload?project_id={proj.id}&message={msg}", status_code=302)


@app.get("/duplicates", response_class=HTMLResponse)
def duplicates_page(
    request: Request,
    project_id: Optional[int] = None,
    threshold: float = 0.75,
    include_similar: str = "1",
    group_filter: str = "all",
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Поиск дубликатов и версий", project_id, message, error)
    proj = ctx["selected_project"]
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == proj.id)
        .order_by(DuplicateGroup.reclaimable_bytes.desc(), DuplicateGroup.id.asc())
        .all()
        if proj
        else []
    )
    if group_filter == "exact":
        groups = [g for g in groups if g.group_type == "exact"]
    elif group_filter == "similar":
        groups = [g for g in groups if g.group_type == "similar"]

    group_items = []
    for g in groups:
        g_files = db.query(FileRecord).filter(FileRecord.duplicate_group_id == g.id).order_by(FileRecord.id.asc()).all()
        group_items.append({"group": g, "files": g_files})

    ctx.update({
        "threshold": threshold,
        "include_similar": include_similar == "1",
        "group_filter": group_filter,
        "group_items": group_items,
    })
    return templates.TemplateResponse(request, "duplicates.html", ctx)


@app.post("/duplicates/analyze")
def duplicates_analyze_submit(
    request: Request,
    project_id: int = Form(...),
    threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    require_role({"admin", "employee", "analyst"})(request, db)
    proj = _get_selected_project(db, project_id)
    if not proj:
        return RedirectResponse(url="/duplicates?error=Проект+не+найден", status_code=302)

    sim_flag = "1" if include_similar is not None else "0"
    analyze_project_duplicates(
        db,
        project_id=proj.id,
        similarity_threshold=threshold,
        include_similar=(sim_flag == "1"),
    )
    all_groups_cnt = db.query(DuplicateGroup).filter(DuplicateGroup.project_id == proj.id).count()
    msg = f"Анализ выполнен: активных и выявленных групп дубликатов и версий — {all_groups_cnt}"
    return RedirectResponse(
        url=f"/duplicates?project_id={proj.id}&threshold={threshold}&include_similar={sim_flag}&message={msg}",
        status_code=302,
    )


@app.get("/deduplicate", response_class=HTMLResponse)
def deduplicate_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Правила и выполнение дедупликации", project_id, message, error)
    proj = ctx["selected_project"]
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.project_id == proj.id)
        .order_by(DuplicateGroup.id.asc())
        .all()
        if proj
        else []
    )
    metrics = build_project_metrics(db, proj.id) if proj else {}
    total_reclaimable = sum(g.reclaimable_bytes for g in groups if g.status in ("pending", "detected"))
    ctx.update({
        "groups": groups,
        "metrics": metrics,
        "total_reclaimable": total_reclaimable,
    })
    return templates.TemplateResponse(request, "deduplicate.html", ctx)


@app.post("/deduplicate/execute")
def deduplicate_execute_submit(
    request: Request,
    project_id: int = Form(...),
    mode: str = Form("link_replace"),
    similarity_threshold: float = Form(0.75),
    include_similar: Optional[str] = Form(None),
    confirm_execution: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    user = require_role({"admin", "analyst"})(request, db)
    proj = _get_selected_project(db, project_id)
    if not proj:
        return RedirectResponse(url="/deduplicate?error=Проект+не+найден", status_code=302)

    if mode == "link_replace" and not confirm_execution:
        return RedirectResponse(
            url=f"/deduplicate?project_id={proj.id}&error=Подтвердите+замену+дубликатов+ссылками",
            status_code=302,
        )

    analyze_project_duplicates(
        db,
        project_id=proj.id,
        similarity_threshold=similarity_threshold,
        include_similar=(include_similar is not None),
    )
    op = execute_deduplication(
        db,
        project_id=proj.id,
        user_id=user.id,
        mode=mode,
        include_similar=(include_similar is not None),
    )
    saved_kb = round(op.saved_bytes / 1024, 2)
    msg = f"Операция #{op.id} выполнена ({op.mode}). Освобождено: {saved_kb} КБ"
    return RedirectResponse(url=f"/deduplicate?project_id={proj.id}&message={msg}", status_code=302)


@app.get("/reports", response_class=HTMLResponse)
def reports_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Отчёт об экономии пространства", project_id, message, error)
    proj = ctx["selected_project"]
    metrics = build_project_metrics(db, proj.id) if proj else {}
    chart_rel = generate_savings_chart(db, proj.id) if proj else None
    chart_url = f"/static/charts/{Path(chart_rel).name}?v={proj.id}" if chart_rel and proj else None

    ctx.update({
        "metrics": metrics,
        "chart_url": chart_url,
    })
    return templates.TemplateResponse(request, "reports.html", ctx)


@app.get("/reports/export.csv")
@app.get("/reports/export-csv")
def export_report_csv(
    request: Request,
    project_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    require_role({"admin", "analyst", "employee"})(request, db)
    proj = _get_selected_project(db, project_id)
    files = db.query(FileRecord).filter(FileRecord.project_id == proj.id).order_by(FileRecord.id.asc()).all() if proj else []

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow([
        "file_id",
        "filename",
        "logical_path",
        "size_bytes",
        "sha256_hash",
        "version_tag",
        "is_latest_version",
        "is_deduplicated",
    ])
    for f in files:
        writer.writerow([
            f.id,
            f.filename,
            f.logical_path,
            f.size_bytes,
            f.sha256_hash,
            f.version_tag,
            f.is_latest_version,
            f.is_deduplicated,
        ])

    buf.seek(0)
    code = proj.code if proj else "all"
    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=dedup_report_{code}.csv"},
    )


@app.get("/operations", response_class=HTMLResponse)
def operations_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp

    ctx = _base_ctx(request, db, user, "Журнал операций и откат", project_id, message, error)
    proj = ctx["selected_project"]
    ops = (
        db.query(DedupOperation)
        .filter(DedupOperation.project_id == proj.id)
        .order_by(DedupOperation.id.desc())
        .all()
        if proj
        else db.query(DedupOperation).order_by(DedupOperation.id.desc()).all()
    )
    ctx["operations"] = ops
    return templates.TemplateResponse(request, "operations.html", ctx)


@app.post("/operations/{op_id}/rollback")
def operation_rollback_submit(
    request: Request,
    op_id: int,
    db: Session = Depends(get_db),
):
    require_role({"admin", "analyst"})(request, db)
    try:
        op = rollback_operation(db, op_id)
        return RedirectResponse(
            url=f"/operations?project_id={op.project_id}&message=Операция+%23{op.id}+успешно+откатана",
            status_code=302,
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/operations?error={str(exc)}",
            status_code=302,
        )


@app.get("/admin", response_class=HTMLResponse)
def admin_page(
    request: Request,
    project_id: Optional[int] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        resp = RedirectResponse(url="/login", status_code=302)
        resp.delete_cookie("session_token", path="/")
        return resp
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Доступ разрешён только администратору")

    ctx = _base_ctx(request, db, user, "Администрирование пользователей и проектов", project_id, message, error)
    users = db.query(User).order_by(User.id.asc()).all()
    projects = db.query(Project).order_by(Project.id.asc()).all()
    ctx.update({
        "users": users,
        "projects": projects,
    })
    return templates.TemplateResponse(request, "admin.html", ctx)


@app.post("/admin/users")
def admin_create_user(
    request: Request,
    username: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    role: str = Form("employee"),
    db: Session = Depends(get_db),
):
    require_role({"admin"})(request, db)
    clean_u = username.strip()
    if db.query(User).filter(User.username == clean_u).first():
        return RedirectResponse(url="/admin?error=Пользователь+с+таким+логином+уже+существует", status_code=302)
    new_u = User(
        username=clean_u,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        role=role,
    )
    db.add(new_u)
    db.commit()
    return RedirectResponse(url=f"/admin?message=Пользователь+{clean_u}+добавлен", status_code=302)


@app.post("/admin/users/{target_user_id}/delete")
def admin_delete_user(
    request: Request,
    target_user_id: int,
    db: Session = Depends(get_db),
):
    current_u = require_role({"admin"})(request, db)
    target_u = db.query(User).filter(User.id == target_user_id).first()
    if not target_u:
        return RedirectResponse(url="/admin?error=Пользователь+не+найден", status_code=302)
    if target_u.id == current_u.id:
        return RedirectResponse(url="/admin?error=Нельзя+удалить+собственную+учётную+запись+во+время+сеанса", status_code=302)

    for proj in db.query(Project).filter(Project.owner_id == target_u.id).all():
        proj.owner_id = current_u.id
    for op in db.query(DedupOperation).filter(DedupOperation.executed_by == target_u.id).all():
        op.executed_by = current_u.id

    deleted_name = target_u.username
    db.delete(target_u)
    db.commit()
    return RedirectResponse(url=f"/admin?message=Пользователь+{deleted_name}+удалён", status_code=302)


@app.post("/admin/projects")
def admin_create_project(
    request: Request,
    code: str = Form(...),
    name: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_role({"admin"})(request, db)
    clean_code = code.strip().upper()
    if db.query(Project).filter(Project.code == clean_code).first():
        return RedirectResponse(url="/admin?error=Проект+с+таким+шифром+уже+существует", status_code=302)
    sdir = str(Path(settings.STORAGE_ROOT) / "projects" / clean_code.lower().replace("-", "_"))
    Path(sdir).mkdir(parents=True, exist_ok=True)
    proj = Project(code=clean_code, name=name.strip(), storage_dir=sdir, owner_id=user.id)
    db.add(proj)
    db.commit()
    return RedirectResponse(url=f"/admin?message=Проект+{clean_code}+создан", status_code=302)


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon():
    icon_path = BASE_DIR / "static" / "favicon.ico"
    if icon_path.exists():
        return FileResponse(icon_path, media_type="image/x-icon")
    return Response(status_code=204)
