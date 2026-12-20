# ПроектныйАрхив — Этап 1 (10.10–15.10): Проектирование

Первый коммит / этап поэтапной загрузки проекта в репозиторий:
`https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапа
- `app/models.py` — реляционная схема БД SQLite (SQLAlchemy ORM): `User`, `Project`, `FileBlob`, `FileRecord`, `DuplicateGroup`, `DedupOperation` и роли RBAC (`admin`, `analyst`, `employee`).
- `app/services/similarity.py` — нормализация имён проектных файлов, извлечение тегов версий и оценка сходства версий (`SequenceMatcher`, порог по умолчанию `0.75`).
- `app/services/dedup_engine.py` — базовое ядро анализа групп дубликатов (`exact` по SHA-256 и `similar` по сходству имён), расчёт экономии и заготовка логики `dry_run` / `link_replace` / `rollback`.

> Примечание: веб-маршруты FastAPI (`app/main.py`), шаблоны Jinja2, тесты и демо-данные добавляются на следующих этапах.
