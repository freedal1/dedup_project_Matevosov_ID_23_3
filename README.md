# ПроектныйАрхив — Этапы 1–7 (10.10–03.12): Полный веб-интерфейс

Поэтапная загрузка проекта в репозиторий:
`https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапов
### Этапы 1–6 (10.10–26.11)
- `app/models.py` — схема БД SQLite (`User`, `Project`, `FileBlob`, `FileRecord`, `DuplicateGroup`, `DedupOperation`, роли RBAC).
- `app/core/config.py`, `app/core/database.py` — конфигурация, SQLAlchemy, `PRAGMA foreign_keys=ON`.
- `app/services/hashing.py` — потоковый расчёт `SHA-256` и пути шардированных блоков CAS.
- `app/services/similarity.py` — расчёт сходства по содержимому (`difflib`), имени и размеру.
- `app/services/storage_service.py` — загрузка файлов, сканирование каталогов, учёт `FileBlob` (`ref_count`).
- `app/services/dedup_engine.py` — группировка `exact`/`similar`, режимы `report_only` / `link_replace`, откат по снимку.

### Этап 7 (27.11–03.12 — Веб-интерфейс)
- `app/core/security.py` — хеширование паролей (`PBKDF2-HMAC-SHA256`), cookie-сессии и проверка ролей RBAC (`admin`, `analyst`, `employee`).
- `app/main.py` — полный набор веб-маршрутов FastAPI: авторизация, дашборд, хранилище, загрузка, поиск дубликатов, правила, отчёт, журнал операций, администрирование.
- **10 HTML-шаблонов в `app/templates/`**:
  1. `base.html` — базовый макет и навигация
  2. `login.html` — авторизация пользователей
  3. `dashboard.html` — сводный дашборд
  4. `storage.html` — обзор хранилища, проектов и файлов
  5. `upload.html` — загрузка файлов и сканирование каталогов
  6. `duplicates.html` — поиск и просмотр групп дубликатов
  7. `deduplicate.html` — правила и запуск дедупликации
  8. `report.html` — отчёт об экономии и статистике
  9. `operations.html` — журнал операций и откат
  10. `admin.html` — администрирование пользователей, ролей и проектов

## Тестовые учётные записи (создаются автоматически при первом запуске)
- `admin` / `admin123` (роль `admin`)
- `analyst` / `analyst123` (роль `analyst`)
- `employee` / `employee123` (роль `employee`)
