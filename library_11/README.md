# ІС «Шкільна бібліотека» (курсовий проєкт з дисципліни «Бази даних»)

Облік бібліотечного фонду та контроль видачі книжок. Python 3.10+, Flask, SQLite, ReportLab.

## Запуск
    pip install flask reportlab
    python app.py
Відкрийте http://127.0.0.1:5000. Під час першого запуску створюється library.db
зі схеми `sql/schema.sql` і тестових даних `sql/seed.sql` (дані умовні).
Скинути базу: видалити library.db і запустити знову.

## Тести
    python test_app.py

## Склад
- app.py – маршрути, бізнес-логіка, SQL-запити, PDF-звіти
- sql/schema.sql – фізична модель (9 таблиць, індекси, тригери)
- sql/seed.sql, sql/gen_seed.py – тестові дані та їх генератор
- templates/, static/ – інтерфейс (static/fonts – шрифт DejaVu Serif для PDF)
