# ПроектныйАрхив — Этапы 1–3 (10.10–05.11): Проектирование, создание проекта и загрузка файлов

Поэтапная загрузка проекта в репозиторий:
`https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапов
### Этап 1 (10.10–15.10 — Проектирование)
- `app/models.py` — реляционная схема БД SQLite (SQLAlchemy ORM): `User`, `Project`, `FileBlob`, `FileRecord`, `DuplicateGroup`, `DedupOperation` и роли RBAC (`admin`, `analyst`, `employee`).
- `app/services/similarity.py` — нормализация имён проектных файлов, извлечение тегов версий и оценка сходства версий (`SequenceMatcher`, порог по умолчанию `0.75`).
- `app/services/dedup_engine.py` — базовое ядро анализа групп дубликатов (`exact` по SHA-256 и `similar` по сходству имён), расчёт экономии и заготовка логики `dry_run` / `link_replace` / `rollback`.

### Этап 2 (16.10–29.10 — Создание проекта)
- `app/core/config.py` — конфигурация приложения, пути до `dedup_local.db`, `storage/blobs/`, `storage/projects/`, `demo_files/` и настройки cookie-сессии.
- `app/core/database.py` — подключение SQLAlchemy engine, `SessionLocal`, создание таблиц и генератор сессий `get_db()`.
- `app/main.py` — приложение FastAPI с `lifespan`, маршрутами `/health`, `/`, `/upload`, `/upload/files`, `/upload/scan`.
- `requirements.txt` — зависимости для запуска этапов 1–3.

### Этап 3 (30.10–05.11 — Загрузка файлов)
- `app/services/hashing.py` — потоковый расчёт `SHA-256` и детерминированный путь блока в CAS (`storage/blobs/<xx>/<hash>`).
- `app/services/storage_service.py` — сохранение загруженных файлов через веб-интерфейс, рекурсивное сканирование каталогов (`demo_files/` или раздела проекта), учёт `FileBlob` с `ref_count`, метаданных `FileRecord` и версий.
- `app/templates/upload.html` — страница загрузки файлов и сканирования каталога проекта.
