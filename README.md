# ПроектныйАрхив — Этапы 1–5 (10.10–19.11): Проектирование, создание проекта, загрузка, точные дубликаты, похожие файлы и версии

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
- `app/services/dedup_engine.py` — группировка точных дубликатов по `(size_bytes, sha256_hash)`, `ref_count`, режимы `dry_run` / `link_replace` и `rollback`.
- `app/templates/duplicates.html` — просмотр групп точных и похожих дубликатов с процентом сходства и отметкой актуальной версии.

### Этап 5 (13.11–19.11 — Похожие файлы и версии)
- `app/services/similarity.py` — расширенный расчёт сходства по **содержимому** (`difflib.SequenceMatcher`), **имени файла** (нормализация суффиксов версий) и **размеру**, настраиваемый порог сходства `threshold` (по умолчанию `0.75`), определение актуальной версии (`is_latest_version`).
- `app/templates/deduplicate.html` — страница настройки правил и запуска дедупликации (режимы `dry_run` / `link_replace`, выбор порога сходства, учёт похожих версий, таблица групп).
- `app/main.py` — добавлены маршруты `/deduplicate` и `/deduplicate/execute`, а также обновлён `/duplicates` для отображения групп `similar`.
