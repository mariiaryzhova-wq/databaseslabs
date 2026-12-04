"""Лабораторна робота №1. Технології доступу до даних.
ІС «Шкільна бібліотека. Облік бібліотечного фонду та контроль видачі книжок».

Стек: Python 3 + Flask + SQLite (модуль sqlite3, DB-API 2.0).
Запуск:  python app.py   ->  http://127.0.0.1:5000
Скидання БД до початкового стану:  python app.py --reset
"""
import os
import sqlite3
import sys
from datetime import date
from flask import Flask, g, jsonify, render_template, request

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("LAB1_DB", os.path.join(BASE, "library_lab1.db"))

app = Flask(__name__)

# ───────────────────────── метадані таблиць ─────────────────────────
# Порядок таблиць: від батьківських до дочірніх (важливий для вставок і видалень).
ORDER = ["category", "book", "book_copy"]

def col(name, label, kind="text", required=False, **extra):
    return dict(name=name, label=label, kind=kind, required=required, **extra)

TABLES = {
    "category": dict(
        title="Категорії", pk="category_id", label_field="category_name",
        cols=[col("category_id", "Код", "pk"),
              col("category_name", "Назва категорії", required=True),
              col("udc_code", "Індекс УДК", required=True),
              col("description", "Опис")]),
    "book": dict(
        title="Книги", pk="book_id", label_field="title",
        cols=[col("book_id", "Код", "pk"),
              col("title", "Назва", required=True),
              col("isbn", "ISBN"),
              col("publication_year", "Рік видання", "int", True),
              col("page_count", "Сторінок", "int", True),
              col("language", "Мова", required=True, default="українська"),
              col("recommended_grade", "Класи"),
              col("category_id", "Категорія", "fk", True, ref="category")]),
    "book_copy": dict(
        title="Примірники", pk="copy_id", label_field="inventory_number",
        cols=[col("copy_id", "Код", "pk"),
              col("inventory_number", "Інв. номер", required=True),
              col("book_id", "Книга", "fk", True, ref="book"),
              col("acquisition_date", "Дата надходження", "date", True),
              col("price", "Ціна, грн", "real", True, default=0),
              col("condition", "Стан", "enum", True, default="хороша",
                  options=["нова", "хороша", "задовільна", "зношена"]),
              col("shelf_code", "Полиця", required=True),
              col("status", "Статус", "enum", True, default="в наявності",
                  options=["в наявності", "видано", "списано"])]),
}

CHECK_MESSAGES = {
    "ck_book_year": "Рік видання має бути в межах 1500–2100.",
    "ck_book_pages": "Кількість сторінок має бути більшою за нуль.",
    "ck_copy_price": "Ціна не може бути від’ємною.",
    "ck_copy_condition": "Недопустиме значення поля «Стан».",
    "ck_copy_status": "Недопустиме значення поля «Статус».",
}

# ───────────────────────── підключення до БД ─────────────────────────
def get_db():
    """Створює (один раз на запит) з’єднання з БД — аналог SqlConnection."""
    if "db" not in g:
        db = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row            # рядки як словники
        db.execute("PRAGMA foreign_keys = ON")  # вмикаємо перевірку зовнішніх ключів
        g.db = db
    return g.db

@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    """Створює БД зі скриптів sql/create_tables.sql та sql/seed.sql."""
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    db = sqlite3.connect(DB_PATH)
    for name in ("create_tables.sql", "seed.sql"):
        with open(os.path.join(BASE, "sql", name), encoding="utf-8") as f:
            db.executescript(f.read())
    db.commit()
    db.close()

# ───────────────────────── обробники сторінок і API ─────────────────────────
@app.route("/")
def index():
    """Головна форма (аналог MainForm)."""
    return render_template("index.html", meta=dict(order=ORDER, tables=TABLES))

@app.route("/api/<table>")
def api_fill(table):
    """Заповнення DataSet даними таблиці — аналог TableAdapter.Fill()."""
    if table not in TABLES:
        return jsonify(ok=False, message="Невідома таблиця."), 404
    pk = TABLES[table]["pk"]
    rows = get_db().execute(f"SELECT * FROM {table} ORDER BY {pk}").fetchall()
    return jsonify(ok=True, rows=[dict(r) for r in rows])

@app.route("/api/update", methods=["POST"])
def api_update():
    """Збереження змін DataSet у БД — аналог TableAdapter.Update().
    Усі зміни виконуються в одній транзакції: або застосовуються повністю, або жодна."""
    changes = request.get_json(force=True) or {}
    db = get_db()
    try:
        idmap = apply_changes(db, changes)
        db.commit()
        return jsonify(ok=True, idmap=idmap)
    except (ValueError, sqlite3.Error) as exc:
        db.rollback()
        return jsonify(ok=False, message=error_text(exc)), 400

def coerce(c, value):
    """Перевірка й приведення значення поля до типу (серверна валідація)."""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if c["required"]:
            raise ValueError(f"Поле «{c['label']}» є обов’язковим.")
        return None
    try:
        if c["kind"] in ("int", "fk"):
            return int(value)
        if c["kind"] == "real":
            return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Поле «{c['label']}» має бути числом.")
    value = str(value).strip()
    if c["kind"] == "date":
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"Поле «{c['label']}» має мати формат РРРР-ММ-ДД.")
    return value

def prepare(table, row, idmap):
    """Готує значення полів рядка; тимчасові (від’ємні) ключі батьківських записів замінює справжніми."""
    values = {}
    for c in TABLES[table]["cols"]:
        if c["kind"] == "pk":
            continue
        v = coerce(c, row.get(c["name"]))
        if c["kind"] == "fk" and v is not None and v < 0:
            v = idmap.get(c["ref"], {}).get(str(v))
            if v is None:
                raise ValueError("Родинний запис ще не збережено: батьківський рядок відсутній.")
        values[c["name"]] = v
    return values

def apply_changes(db, changes):
    idmap = {t: {} for t in ORDER}
    # 1) вставки та оновлення: від батьківських таблиць до дочірніх
    for table in ORDER:
        part = changes.get(table) or {}
        pk = TABLES[table]["pk"]
        for row in part.get("added", []):
            vals = prepare(table, row, idmap)
            names = list(vals)
            cur = db.execute(
                f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                [vals[n] for n in names])
            idmap[table][str(row[pk])] = cur.lastrowid
        for row in part.get("modified", []):
            vals = prepare(table, row, idmap)
            sets = ", ".join(f"{n} = ?" for n in vals)
            db.execute(f"UPDATE {table} SET {sets} WHERE {pk} = ?", [*vals.values(), row[pk]])
    # 2) видалення: від дочірніх таблиць до батьківських
    for table in reversed(ORDER):
        pk = TABLES[table]["pk"]
        for key in (changes.get(table) or {}).get("deleted", []):
            db.execute(f"DELETE FROM {table} WHERE {pk} = ?", [int(key)])
    return idmap

def error_text(exc):
    """Переклад службових повідомлень СУБД у зрозумілі користувачеві."""
    msg = str(exc)
    if isinstance(exc, ValueError):
        return msg
    if "FOREIGN KEY" in msg:
        return ("Операцію відхилено: порушено посилальну цілісність — "
                "існують пов’язані записи (спочатку видаліть підпорядковані записи).")
    if "UNIQUE constraint failed" in msg:
        field = msg.split(":")[-1].strip()
        table, _, name = field.partition(".")
        label = next((c["label"] for c in TABLES.get(table, {}).get("cols", []) if c["name"] == name), field)
        return f"Значення поля «{label}» має бути унікальним: такий запис уже існує."
    if "CHECK constraint failed" in msg:
        name = msg.split(":")[-1].strip()
        return CHECK_MESSAGES.get(name, "Порушено обмеження коректності даних.")
    if "NOT NULL" in msg:
        return "Не заповнено обов’язкове поле."
    return msg

if __name__ == "__main__":
    if "--reset" in sys.argv or not os.path.exists(DB_PATH):
        init_db()
        print("БД створено:", DB_PATH)
    if "--reset" not in sys.argv:
        app.run(debug=False)
