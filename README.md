# ПроектныйАрхив — Этапы 1–8 (10.10–18.12): Полная реализация, тестирование и доработка

Репозиторий: `https://github.com/freedal1/dedup_project_Matevosov_ID_23_3`

## Состав этапов
- **10.10–15.10 (Проектирование):** `app/models.py`, `app/services/similarity.py`, `app/services/dedup_engine.py`.
- **16.10–29.10 (Создание проекта):** `app/core/config.py`, `app/core/database.py`, `app/main.py`, `requirements.txt`.
- **30.10–05.11 (Загрузка файлов):** `app/services/hashing.py`, `app/services/storage_service.py`, `app/templates/upload.html`.
- **06.11–12.11 (Точные дубликаты):** группировка по размеру и `SHA-256`, `file_blobs`, учёт `ref_count`, `app/templates/duplicates.html`.
- **13.11–19.11 (Похожие файлы и версии):** `difflib`, сходство по содержимому/имени/размеру, порог сходства, актуальная версия, `app/templates/deduplicate.html`.
- **20.11–26.11 (Дедупликация и откат):** `report_only` и `link_replace`, расчёт сэкономленных байт, журнал операций и откат, `app/templates/operations.html`.
- **27.11–03.12 (Веб-интерфейс):** `app/core/security.py`, `app/main.py` и 10 HTML-шаблонов в `app/templates/`.
- **04.12–18.12 (Тестирование и доработка):** `tests/test_dedup_system.py`, `demo_files/`, проверка сборки и регрессионные тесты.

## Запуск тестов
```bash
pytest -q
```
