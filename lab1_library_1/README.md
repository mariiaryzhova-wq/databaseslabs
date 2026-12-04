# Лабораторна робота №1 — ІС «Шкільна бібліотека» (Flask + SQLite)

Додаток із 3 таблицями (category, book, book_copy): огляд, навігація, додавання/видалення/редагування,
форма «Книга – примірники» (вид → Книга – примірники).

    pip install flask
    python app.py          # перший запуск створює library_lab1.db зі sql/create_tables.sql та sql/seed.sql
    # відкрити http://127.0.0.1:5000
    python app.py --reset  # скинути БД до початкового стану

Файли: app.py (сервер, доступ до БД), templates/index.html, static/app.js (форма, навігатор, DataSet-аналог), static/style.css, sql/.
