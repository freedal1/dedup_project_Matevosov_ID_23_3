from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "sqlite:///./dedup_local.db"
    SECRET_KEY: str = "dedup-project-dev-secret-key-2026"
    STORAGE_ROOT: str = str(Path("storage"))

    @property
    def database_url(self) -> str:
        return self.DATABASE_URL

    @property
    def secret_key(self) -> str:
        return self.SECRET_KEY

    @property
    def storage_root(self) -> str:
        return self.STORAGE_ROOT


settings = Settings()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
STORAGE_ROOT = Path(settings.STORAGE_ROOT)
if not STORAGE_ROOT.is_absolute():
    STORAGE_ROOT = (BASE_DIR / STORAGE_ROOT).resolve()

BLOBS_PATH = STORAGE_ROOT / "blobs"
PROJECTS_PATH = STORAGE_ROOT / "projects"
CHARTS_PATH = BASE_DIR / "app" / "static" / "charts"

BLOBS_PATH.mkdir(parents=True, exist_ok=True)
PROJECTS_PATH.mkdir(parents=True, exist_ok=True)
CHARTS_PATH.mkdir(parents=True, exist_ok=True)
