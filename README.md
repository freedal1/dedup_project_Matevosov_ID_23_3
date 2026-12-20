# ПроектныйАрхив — Этапы 1–4 (10.10–12.11): Проектирование, создание проекта, загрузка файлов и точные дубликаты

Поэтапная загрузка проекта в репозиторий:
`https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапов
### Этап 1 (10.10–15.10 — Проектирование)
- `app/models.py` — реляционная схема БД SQLite (`User`, `Project`, `FileBlob`, `FileRecord`, `DuplicateGroup`, `DedupOperation`, роли RBAC).
- `app/services/similarity.py` — нормализация имён проектных файлов, извлечение версий и оценка сходства (`SequenceMatcher`).

### Этап 2 (16.10–29.10 — Создание проекта)
- `app/core/config.py` — конфигурация путей и параметров приложения.
- `app/core/database.py` — движок SQLAlchemy, `PRAGMA foreign_keys=ON`, `init_db()`, `get_db()`.
- `requirements.txt` — зависимости проекта.

### Этап 3 (30.10–05.11 — Загрузка файлов)
- `app/services/hashing.py` — потоковый расчёт `SHA-256` и шардированные пути CAS (`blobs/<xx>/<hash>`).
- `app/services/storage_service.py` — загрузка файлов через веб-форму, сканирование каталогов, учёт `FileBlob` (`ref_count`) и версий.
- `app/templates/upload.html` — страница загрузки файлов и сканирования каталога.

### Этап 4 (06.11–12.11 — Точные дубликаты)
- `app/services/dedup_engine.py` — расширена группировка точных дубликатов по `(size_bytes, sha256_hash)` с проверкой `FileBlob`, пересчётом `ref_count` при замене ссылками (`link_replace`) и восстановлением счётчиков при `rollback`.
- `app/templates/duplicates.html` — веб-страница просмотра групп точных дубликатов (с фильтрацией по размеру/SHA-256, отображением `ref_count` и запуском анализа).
- `app/main.py` — добавлены маршруты `/duplicates` и `/duplicates/analyze`.
