from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True)
class Settings:
    app_name: str = "ПроектныйАрхив – Система дедупликации данных"
    base_dir: Path = BASE_DIR
    db_path: Path = BASE_DIR / "dedup_local.db"
    storage_dir: Path = BASE_DIR / "storage"
    blobs_dir: Path = BASE_DIR / "storage" / "blobs"
    projects_dir: Path = BASE_DIR / "storage" / "projects"
    demo_files_dir: Path = BASE_DIR / "demo_files"
    templates_dir: Path = BASE_DIR / "app" / "templates"
    session_cookie_name: str = "dedup_session"
    session_secret: str = "dev-secret-change-in-production"
    default_similarity_threshold: float = 0.75

    @property
    def sqlalchemy_database_url(self) -> str:
        return f"sqlite:///{self.db_path}"


settings = Settings()
