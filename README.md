# ПроектныйАрхив — Этапы 1–6 (10.10–26.11): Проектирование, создание проекта, загрузка, точные дубликаты, похожие файлы и версии, дедупликация и откат

Поэтапная загрузка проекта в репозиторий:
`https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапов
### Этап 1 (10.10–15.10 — Проектирование)
- `app/models.py` — реляционная схема БД SQLite (`User`, `Project`, `FileBlob`, `FileRecord`, `DuplicateGroup`, `DedupOperation`, роли RBAC).

### Этап 2 (16.10–29.10 — Создание проекта)
- `app/core/config.py` — конфигурация путей и параметров приложения.
- `app/core/database.py` — движок SQLAlchemy, `PRAGMA foreign_keys=ON`, `init_db()`, `get_db()`.
- `requirements.txt` — зависимости проекта.

### Этап 3 (30.10–05.11 — Загрузка файлов)
- `app/services/hashing.py` — потоковый расчёт `SHA-256` и шардированные пути CAS (`blobs/<xx>/<hash>`).
- `app/services/storage_service.py` — загрузка файлов через веб-форму, сканирование каталогов, учёт `FileBlob` (`ref_count`) и версий.
- `app/templates/upload.html` — страница загрузки файлов и сканирования каталога.

### Этап 4 (06.11–12.11 — Точные дубликаты)
- `app/services/dedup_engine.py` — группировка точных дубликатов по `(size_bytes, sha256_hash)`, `ref_count`.
- `app/templates/duplicates.html` — просмотр групп дубликатов и версий.

### Этап 5 (13.11–19.11 — Похожие файлы и версии)
- `app/services/similarity.py` — расчёт сходства по содержимому (`difflib`), имени и размеру, порог сходства, определение актуальной версии.
- `app/templates/deduplicate.html` — настройка правил и запуск дедупликации.

### Этап 6 (20.11–26.11 — Дедупликация и откат)
- `app/services/dedup_engine.py` — поддержка режимов `report_only` (и совместимого алиаса `dry_run`) и `link_replace`, точный расчёт сэкономленных байт, сохранение JSON-снимка и откат (`rollback_operation`) с пересчётом `ref_count` и статусов групп.
- `app/templates/operations.html` — журнал операций дедупликации с метриками сэкономленного объёма и кнопкой отката (`rollback`).
- `app/main.py` — добавлены маршруты `/operations` и `/operations/{operation_id}/rollback`, а также поддержка `report_only` в `/deduplicate/execute`.
