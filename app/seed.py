from pathlib import Path
from sqlalchemy.orm import Session
from app.models import User, Project
from app.core.security import hash_password
from app.core.config import settings
from app.services.storage_service import scan_directory_into_project
from app.services.dedup_engine import analyze_project_duplicates


def init_demo_data(db: Session) -> None:
    users_seed = [
        ("admin", "Матевосов И.С.", "admin123", "admin"),
        ("engineer", "Волков Д.И.", "eng123", "employee"),
        ("architect", "Соколова Е.М.", "arch123", "employee"),
        ("estimator", "Кузнецов П.Р.", "est123", "employee"),
        ("analyst", "Морозова Н.К.", "analyst123", "analyst"),
    ]
    users_by_name = {}
    for uname, full_name, pwd, role in users_seed:
        u = db.query(User).filter(User.username == uname).first()
        if not u:
            u = User(
                username=uname,
                full_name=full_name,
                password_hash=hash_password(pwd),
                role=role,
            )
            db.add(u)
            db.flush()
        else:
            if uname == "admin" and u.full_name != "Матевосов И.С.":
                u.full_name = "Матевосов И.С."
                db.add(u)
        users_by_name[uname] = u

    projects_seed = [
        ("PRJ-ROD-01", "ЖК «Родина Переделкино»", "rodina_peredelkino", users_by_name["analyst"].id),
        ("PRJ-MICH-02", "ЖК «Мичуринский парк»", "michurinskiy_park", users_by_name["analyst"].id),
        ("PRJ-SOL-03", "ТРЦ «Солнцево Парк»", "solntsevo_park", users_by_name["admin"].id),
    ]
    projects_by_code = {}
    for code, name, sdir, owner_id in projects_seed:
        proj = db.query(Project).filter(Project.code == code).first()
        if not proj:
            full_sdir = str(Path(settings.STORAGE_ROOT) / "projects" / sdir)
            Path(full_sdir).mkdir(parents=True, exist_ok=True)
            proj = Project(
                code=code,
                name=name,
                storage_dir=full_sdir,
                owner_id=owner_id,
            )
            db.add(proj)
            db.flush()
        projects_by_code[code] = proj

    db.commit()

    demo_root = Path("demo_files")
    for code, sdir in [
        ("PRJ-ROD-01", "rodina_peredelkino"),
        ("PRJ-MICH-02", "michurinskiy_park"),
        ("PRJ-SOL-03", "solntsevo_park"),
    ]:
        proj = projects_by_code[code]
        p_demo_dir = demo_root / sdir
        if p_demo_dir.exists() and len(proj.files) == 0:
            scan_directory_into_project(db, proj, p_demo_dir)
            analyze_project_duplicates(db, project_id=proj.id, similarity_threshold=0.75, include_similar=True)
