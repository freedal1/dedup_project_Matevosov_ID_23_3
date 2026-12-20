# ПроектныйАрхив — Этапы 1–2 (10.10–29.10): Проектирование и создание проекта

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
- `app/main.py` — каркас приложения FastAPI с `lifespan`, проверкой состояния БД и базовыми маршрутами `/health` и `/`.
- `requirements.txt` — минимальные зависимости для запуска этапов 1–2.
