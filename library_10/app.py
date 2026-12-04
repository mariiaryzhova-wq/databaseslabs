"""ІС «Шкільна бібліотека». Облік бібліотечного фонду та контроль видачі книжок.
Flask + SQLite. Запуск: python app.py  ->  http://127.0.0.1:5000"""
import io, os, sqlite3
from datetime import date, timedelta
from flask import Flask, g, render_template, request, redirect, url_for, flash, send_file, abort

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "library.db")
FINE_PER_DAY = 0.50          # розрахунковий штраф, грн за добу прострочення
LOAN_DAYS = 14               # стандартний термін абонемента
MAX_RENEWALS = 2

app = Flask(__name__)
app.secret_key = "school-library-dev-key"

# ───────────────────────── робота з БД ─────────────────────────
def get_db():
    if "db" not in g:
        db = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        # SQLite LIKE не враховує регістр кирилиці, тому власна функція пошуку підрядка
        db.create_function("contains", 2, lambda t, q: 1 if q.lower() in (t or "").lower() else 0)
        g.db = db
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    db = sqlite3.connect(DB_PATH)
    db.executescript(open(os.path.join(BASE, "sql", "schema.sql"), encoding="utf-8").read())
    db.executescript(open(os.path.join(BASE, "sql", "seed.sql"), encoding="utf-8").read())
    db.commit(); db.close()

def q(sql, args=()):
    return get_db().execute(sql, args).fetchall()

def q1(sql, args=()):
    return get_db().execute(sql, args).fetchone()

def today():
    return date.today().isoformat()

def db_error_text(e):
    m = str(e)
    if "FOREIGN KEY" in m:
        return "Операцію відхилено: є пов’язані записи (посилальна цілісність)."
    if "UNIQUE" in m:
        return "Значення має бути унікальним: такий запис уже існує."
    if "CHECK constraint" in m:
        return "Порушено обмеження коректності даних (перевірте значення полів)."
    if "NOT NULL" in m:
        return "Не заповнено обов’язкове поле."
    return m  # повідомлення тригерів бізнес-правил

# ───────────────────────── допоміжні SQL-вирази ─────────────────────────
DELAY = "MAX(0, CAST(julianday(COALESCE(l.return_date, :today)) - julianday(l.due_date) AS INTEGER))"
FIO = "{a}.last_name || ' ' || {a}.first_name || COALESCE(' ' || {a}.middle_name, '')"

def delay_fine(days, kind="абонемент"):
    return round(days * FINE_PER_DAY, 2) if kind == "абонемент" else 0.0

def sort_clause(allowed, default):
    col = request.args.get("sort", default)
    if col not in allowed:
        col = default
    d = "DESC" if request.args.get("dir") == "desc" else "ASC"
    return allowed[col], col, d

@app.context_processor
def helpers():
    def sort_url(col):
        args = request.args.to_dict(flat=False)
        cur = request.args.get("sort"); d = request.args.get("dir")
        args["sort"] = [col]
        args["dir"] = ["desc" if (cur == col and d != "desc") else "asc"]
        return url_for(request.endpoint, **{k: v for k, v in args.items()}, **request.view_args)
    def arrow(col):
        if request.args.get("sort") == col:
            return " ▼" if request.args.get("dir") == "desc" else " ▲"
        return ""
    return dict(sort_url=sort_url, arrow=arrow, today=today(), fine_rate=FINE_PER_DAY)

# ───────────────────────── універсальні форми ─────────────────────────
def F(name, label, type="text", required=False, options=None, value=None, hint=None, step=None):
    return dict(name=name, label=label, type=type, required=required, options=options or [], value=value, hint=hint, step=step)

def read_form(fields):
    data, errors = {}, []
    for f in fields:
        if f["type"] == "multiselect":
            data[f["name"]] = request.form.getlist(f["name"])
            continue
        v = (request.form.get(f["name"]) or "").strip()
        if v == "":
            if f["required"]:
                errors.append(f"Поле «{f['label']}» обов’язкове.")
            data[f["name"]] = None
            continue
        if f["type"] == "number":
            try:
                v = float(v) if (f.get("step") or "1") != "1" else int(v)
            except ValueError:
                errors.append(f"Поле «{f['label']}» має бути числом."); v = None
        data[f["name"]] = v
    return data, errors

def save_row(table, pk, fields, data, row_id=None):
    cols = [f["name"] for f in fields if f["type"] != "multiselect"]
    db = get_db()
    if row_id is None:
        cur = db.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [data[c] for c in cols])
        row_id = cur.lastrowid
    else:
        db.execute(f"UPDATE {table} SET {', '.join(c + ' = ?' for c in cols)} WHERE {pk} = ?", [data[c] for c in cols] + [row_id])
    return row_id

def form_page(title, fields, back, row=None, extra=None, submit="Зберегти"):
    values = dict(row) if row else {}
    for f in fields:
        if f["name"] in request.form and f["type"] != "multiselect":
            values[f["name"]] = request.form.get(f["name"])
        elif f["type"] == "multiselect" and request.method == "POST":
            values[f["name"]] = request.form.getlist(f["name"])
    return render_template("form.html", title=title, fields=fields, values=values, back=back, extra=extra, submit=submit)

def confirm_page(what, back, details=None):
    return render_template("confirm.html", what=what, back=back, details=details)

# ───────────────────────── головна ─────────────────────────
@app.route("/")
def index():
    t = today()
    stats = dict(
        titles=q1("SELECT COUNT(*) c FROM book")["c"],
        stock=q1("SELECT COUNT(*) c FROM book_copy WHERE status = 'в наявності'")["c"],
        issued=q1("SELECT COUNT(*) c FROM book_copy WHERE status = 'видано'")["c"],
        written=q1("SELECT COUNT(*) c FROM book_copy WHERE status = 'списано'")["c"],
        overdue=q1("SELECT COUNT(*) c FROM loan WHERE return_date IS NULL AND due_date < ?", (t,))["c"],
        readers=q1("SELECT COUNT(*) c FROM reader WHERE reader_status = 'активний'")["c"],
    )
    recent = q(f"""SELECT l.loan_id, l.issue_date, l.due_date, l.return_date, r.last_name || ' ' || r.first_name AS reader,
                   b.title, bc.inventory_number
                   FROM loan l JOIN reader r USING (reader_id) JOIN book_copy bc USING (copy_id) JOIN book b USING (book_id)
                   ORDER BY l.issue_date DESC, l.loan_id DESC LIMIT 8""")
    return render_template("index.html", s=stats, recent=recent)

# ───────────────────────── книги ─────────────────────────
def book_fields():
    pubs = [(r["publisher_id"], r["publisher_name"]) for r in q("SELECT * FROM publisher ORDER BY publisher_name")]
    cats = [(r["category_id"], r["category_name"]) for r in q("SELECT * FROM category ORDER BY category_name")]
    auth = [(r["author_id"], f"{r['last_name']} {r['first_name']}") for r in q("SELECT * FROM author ORDER BY last_name, first_name")]
    return [
        F("title", "Назва", required=True),
        F("authors", "Автори (Ctrl + клік для вибору кількох)", "multiselect", options=auth),
        F("isbn", "ISBN"),
        F("publication_year", "Рік видання", "number", True),
        F("page_count", "Кількість сторінок", "number", True),
        F("language", "Мова", required=True, value="українська"),
        F("recommended_grade", "Рекомендовані класи", hint="наприклад, 5-8"),
        F("publisher_id", "Видавництво", "select", True, pubs),
        F("category_id", "Категорія", "select", True, cats),
        F("annotation", "Анотація", "textarea"),
    ]

@app.route("/books")
def books():
    a = request.args
    where, p = ["1=1"], {"today": today()}
    if a.get("q"):
        where.append("(contains(b.title, :q) OR contains(b.isbn, :q) OR EXISTS (SELECT 1 FROM book_author ba JOIN author au USING (author_id) WHERE ba.book_id = b.book_id AND contains(au.last_name || ' ' || au.first_name, :q)))")
        p["q"] = a["q"]
    cats = a.getlist("category")
    if cats:
        keys = []
        for i, c in enumerate(cats):
            p[f"c{i}"] = c; keys.append(f":c{i}")
        where.append(f"b.category_id IN ({', '.join(keys)})")
    if a.get("publisher"):
        where.append("b.publisher_id = :pub"); p["pub"] = a["publisher"]
    if a.get("language"):
        where.append("b.language = :lang"); p["lang"] = a["language"]
    if a.get("year_from"):
        where.append("b.publication_year >= :yf"); p["yf"] = a["year_from"]
    if a.get("year_to"):
        where.append("b.publication_year <= :yt"); p["yt"] = a["year_to"]
    if a.get("available"):
        where.append("EXISTS (SELECT 1 FROM book_copy x WHERE x.book_id = b.book_id AND x.status = 'в наявності')")
    order, col, d = sort_clause({"title": "b.title", "authors": "authors", "year": "b.publication_year",
                                 "category": "c.category_name", "avail": "avail"}, "title")
    rows = q(f"""SELECT b.book_id, b.title, b.isbn, b.publication_year, b.language, b.recommended_grade,
        c.category_name, p.publisher_name,
        (SELECT group_concat(n, ', ') FROM (SELECT au.last_name || ' ' || substr(au.first_name, 1, 1) || '.' AS n
            FROM book_author ba JOIN author au USING (author_id) WHERE ba.book_id = b.book_id ORDER BY ba.author_order)) AS authors,
        (SELECT COUNT(*) FROM book_copy x WHERE x.book_id = b.book_id AND x.status <> 'списано') AS total,
        (SELECT COUNT(*) FROM book_copy x WHERE x.book_id = b.book_id AND x.status = 'в наявності') AS avail
        FROM book b JOIN category c USING (category_id) JOIN publisher p USING (publisher_id)
        WHERE {' AND '.join(where)} ORDER BY {order} {d}, b.title""", p)
    return render_template("books.html", rows=rows,
        categories=q("SELECT * FROM category ORDER BY category_name"),
        publishers=q("SELECT * FROM publisher ORDER BY publisher_name"),
        languages=q("SELECT DISTINCT language FROM book ORDER BY language"), sel_cats=cats)

def save_book(row_id=None):
    fields = book_fields()
    data, errors = read_form(fields)
    if errors:
        for e in errors: flash(e, "err")
        return None
    db = get_db()
    try:
        bid = save_row("book", "book_id", fields, data, row_id)
        db.execute("DELETE FROM book_author WHERE book_id = ?", (bid,))
        for i, aid in enumerate(data["authors"], 1):
            db.execute("INSERT INTO book_author (book_id, author_id, author_order) VALUES (?, ?, ?)", (bid, aid, i))
        db.commit()
        return bid
    except sqlite3.DatabaseError as e:
        db.rollback(); flash(db_error_text(e), "err")
        return None

@app.route("/books/new", methods=["GET", "POST"])
def book_new():
    if request.method == "POST":
        bid = save_book()
        if bid:
            flash("Книгу додано. Тепер додайте її примірники.", "ok")
            return redirect(url_for("book_detail", book_id=bid))
    return form_page("Нова книга", book_fields(), url_for("books"))

@app.route("/books/<int:book_id>/edit", methods=["GET", "POST"])
def book_edit(book_id):
    row = q1("SELECT * FROM book WHERE book_id = ?", (book_id,)) or abort(404)
    if request.method == "POST":
        if save_book(book_id):
            flash("Зміни збережено.", "ok")
            return redirect(url_for("book_detail", book_id=book_id))
    row = dict(row)
    row["authors"] = [str(r["author_id"]) for r in q("SELECT author_id FROM book_author WHERE book_id = ?", (book_id,))]
    return form_page("Редагування книги", book_fields(), url_for("book_detail", book_id=book_id), row)

@app.route("/books/<int:book_id>/delete", methods=["GET", "POST"])
def book_delete(book_id):
    row = q1("SELECT * FROM book WHERE book_id = ?", (book_id,)) or abort(404)
    n = q1("SELECT COUNT(*) c FROM book_copy WHERE book_id = ?", (book_id,))["c"]
    if request.method == "POST":
        if n:
            flash(f"Видалення заборонено: у фонді є примірники цієї книги ({n}). Спочатку видаліть або перенесіть примірники.", "err")
            return redirect(url_for("book_detail", book_id=book_id))
        db = get_db()
        try:
            db.execute("DELETE FROM book WHERE book_id = ?", (book_id,)); db.commit()
            flash("Книгу видалено.", "ok")
            return redirect(url_for("books"))
        except sqlite3.DatabaseError as e:
            db.rollback(); flash(db_error_text(e), "err")
            return redirect(url_for("book_detail", book_id=book_id))
    return confirm_page(f"книгу «{row['title']}»", url_for("book_detail", book_id=book_id),
                        f"Примірників у фонді: {n}" + (" — видалення буде заборонено." if n else ""))

@app.route("/books/<int:book_id>")
def book_detail(book_id):
    b = q1("""SELECT b.*, c.category_name, c.udc_code, p.publisher_name, p.city FROM book b
              JOIN category c USING (category_id) JOIN publisher p USING (publisher_id) WHERE book_id = ?""", (book_id,)) or abort(404)
    authors = q("SELECT au.* FROM book_author ba JOIN author au USING (author_id) WHERE ba.book_id = ? ORDER BY ba.author_order", (book_id,))
    copies = q("""SELECT bc.*, (SELECT r.last_name || ' ' || r.first_name FROM loan l JOIN reader r USING (reader_id)
                  WHERE l.copy_id = bc.copy_id AND l.return_date IS NULL) AS holder
                  FROM book_copy bc WHERE book_id = ? ORDER BY inventory_number""", (book_id,))
    return render_template("book_detail.html", b=b, authors=authors, copies=copies)

# ───────────────────────── примірники ─────────────────────────
def copy_fields():
    nxt = q1("SELECT COALESCE(MAX(copy_id), 0) + 1 n FROM book_copy")["n"]
    return [
        F("inventory_number", "Інвентарний номер", required=True, value=f"Б-{nxt:06d}"),
        F("acquisition_date", "Дата надходження", "date", True, value=today()),
        F("acquisition_source", "Джерело надходження", "select", True,
          [(x, x) for x in ("закупівля", "дарунок", "державне замовлення", "заміна втраченої")]),
        F("price", "Вартість, грн", "number", True, step="0.01"),
        F("condition", "Фізичний стан", "select", True, [(x, x) for x in ("нова", "хороша", "задовільна", "зношена")], value="хороша"),
        F("shelf_code", "Полицьковий індекс", required=True, hint="наприклад, У-1.01"),
    ]

@app.route("/books/<int:book_id>/copies/new", methods=["GET", "POST"])
def copy_new(book_id):
    b = q1("SELECT * FROM book WHERE book_id = ?", (book_id,)) or abort(404)
    fields = copy_fields()
    if request.method == "POST":
        data, errors = read_form(fields)
        for e in errors: flash(e, "err")
        if not errors:
            data["book_id"] = book_id
            db = get_db()
            try:
                cols = list(data)
                db.execute(f"INSERT INTO book_copy ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [data[c] for c in cols])
                db.commit(); flash("Примірник додано до фонду.", "ok")
                return redirect(url_for("book_detail", book_id=book_id))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page(f"Новий примірник: {b['title']}", fields, url_for("book_detail", book_id=book_id))

@app.route("/copies/<int:copy_id>/edit", methods=["GET", "POST"])
def copy_edit(copy_id):
    row = q1("SELECT * FROM book_copy WHERE copy_id = ?", (copy_id,)) or abort(404)
    fields = copy_fields()
    if request.method == "POST":
        data, errors = read_form(fields)
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                save_row("book_copy", "copy_id", fields, data, copy_id); db.commit()
                flash("Зміни збережено.", "ok")
                return redirect(url_for("book_detail", book_id=row["book_id"]))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page(f"Редагування примірника {row['inventory_number']}", fields, url_for("book_detail", book_id=row["book_id"]), row)

@app.route("/copies/<int:copy_id>/delete", methods=["GET", "POST"])
def copy_delete(copy_id):
    row = q1("SELECT * FROM book_copy WHERE copy_id = ?", (copy_id,)) or abort(404)
    back = url_for("book_detail", book_id=row["book_id"])
    n = q1("SELECT COUNT(*) c FROM loan WHERE copy_id = ?", (copy_id,))["c"]
    if request.method == "POST":
        db = get_db()
        try:
            db.execute("DELETE FROM book_copy WHERE copy_id = ?", (copy_id,)); db.commit()
            flash("Примірник видалено.", "ok")
        except sqlite3.DatabaseError as e:
            db.rollback()
            flash(f"Видалення заборонено: за примірником є записи видачі ({n}). Використайте списання." if n else db_error_text(e), "err")
        return redirect(back)
    return confirm_page(f"примірник {row['inventory_number']}", back,
                        f"Записів видачі за примірником: {n}" + (" — видалення буде заборонено, використайте списання." if n else ""))

@app.route("/copies/<int:copy_id>/writeoff", methods=["GET", "POST"])
def copy_writeoff(copy_id):
    row = q1("SELECT * FROM book_copy WHERE copy_id = ?", (copy_id,)) or abort(404)
    back = url_for("book_detail", book_id=row["book_id"])
    fields = [F("write_off_date", "Дата списання", "date", True, value=today()),
              F("write_off_reason", "Причина списання", "select", True,
                [(x, x) for x in ("зношеність", "втрата читачем", "застарілий зміст", "пошкодження")])]
    if request.method == "POST":
        data, errors = read_form(fields)
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                db.execute("UPDATE book_copy SET status = 'списано', write_off_date = ?, write_off_reason = ? WHERE copy_id = ?",
                           (data["write_off_date"], data["write_off_reason"], copy_id)); db.commit()
                flash("Примірник списано з фонду.", "ok"); return redirect(back)
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page(f"Списання примірника {row['inventory_number']}", fields, back, submit="Списати")

# ───────────────────────── читачі ─────────────────────────
def reader_fields():
    return [
        F("card_number", "№ читацького квитка", required=True, value=f"ЧБ-{q1('SELECT COALESCE(MAX(reader_id),0)+1 n FROM reader')['n']:04d}"),
        F("last_name", "Прізвище", required=True), F("first_name", "Ім’я", required=True), F("middle_name", "По батькові"),
        F("birth_date", "Дата народження", "date", True),
        F("reader_type", "Категорія читача", "select", True, [(x, x) for x in ("учень", "вчитель", "працівник")]),
        F("class_name", "Клас", hint="обов’язковий для учнів, наприклад 7-Б"),
        F("phone", "Телефон"),
        F("registration_date", "Дата запису", "date", True, value=today()),
        F("reader_status", "Статус", "select", True, [("активний", "активний"), ("заблокований", "заблокований")]),
    ]

@app.route("/readers")
def readers():
    a = request.args
    where, p = ["1=1"], {"today": today()}
    if a.get("q"):
        where.append("contains(r.last_name || ' ' || r.first_name || ' ' || r.card_number || ' ' || COALESCE(r.class_name, ''), :q)"); p["q"] = a["q"]
    if a.get("type"):
        where.append("r.reader_type = :t"); p["t"] = a["type"]
    if a.get("class_name"):
        where.append("r.class_name = :c"); p["c"] = a["class_name"]
    if a.get("status"):
        where.append("r.reader_status = :s"); p["s"] = a["status"]
    if a.get("has_debt"):
        where.append("EXISTS (SELECT 1 FROM loan l WHERE l.reader_id = r.reader_id AND l.return_date IS NULL AND l.due_date < :today)")
    order, col, d = sort_clause({"name": "r.last_name", "class": "r.class_name", "card": "r.card_number",
                                 "age": "r.birth_date", "active": "active"}, "name")
    rows = q(f"""SELECT r.*, CAST((julianday(:today) - julianday(r.birth_date)) / 365.25 AS INTEGER) AS age,
        (SELECT COUNT(*) FROM loan l WHERE l.reader_id = r.reader_id AND l.return_date IS NULL) AS active,
        (SELECT COUNT(*) FROM loan l WHERE l.reader_id = r.reader_id AND l.return_date IS NULL AND l.due_date < :today) AS overdue
        FROM reader r WHERE {' AND '.join(where)} ORDER BY {order} {d}, r.last_name""", p)
    return render_template("readers.html", rows=rows, classes=q("SELECT DISTINCT class_name FROM reader WHERE class_name IS NOT NULL ORDER BY class_name"))

@app.route("/readers/new", methods=["GET", "POST"])
def reader_new():
    return reader_save(None)

@app.route("/readers/<int:reader_id>/edit", methods=["GET", "POST"])
def reader_edit(reader_id):
    return reader_save(reader_id)

def reader_save(reader_id):
    row = None
    if reader_id:
        row = q1("SELECT * FROM reader WHERE reader_id = ?", (reader_id,)) or abort(404)
    fields = reader_fields()
    if request.method == "POST":
        data, errors = read_form(fields)
        if data.get("reader_type") == "учень" and not data.get("class_name"):
            errors.append("Для учня потрібно вказати клас.")
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                rid = save_row("reader", "reader_id", fields, data, reader_id); db.commit()
                flash("Читача збережено.", "ok"); return redirect(url_for("reader_detail", reader_id=rid))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page("Редагування читача" if reader_id else "Новий читач", fields,
                     url_for("readers") if not reader_id else url_for("reader_detail", reader_id=reader_id), row)

@app.route("/readers/<int:reader_id>")
def reader_detail(reader_id):
    r = q1("SELECT * FROM reader WHERE reader_id = ?", (reader_id,)) or abort(404)
    loans = q(f"""SELECT l.*, b.title, bc.inventory_number, {DELAY} AS delay
                  FROM loan l JOIN book_copy bc USING (copy_id) JOIN book b USING (book_id)
                  WHERE l.reader_id = :rid ORDER BY l.return_date IS NOT NULL, l.issue_date DESC""", {"rid": reader_id, "today": today()})
    return render_template("reader_detail.html", r=r, loans=loans)

@app.route("/readers/<int:reader_id>/delete", methods=["GET", "POST"])
def reader_delete(reader_id):
    r = q1("SELECT * FROM reader WHERE reader_id = ?", (reader_id,)) or abort(404)
    n = q1("SELECT COUNT(*) c FROM loan WHERE reader_id = ?", (reader_id,))["c"]
    back = url_for("reader_detail", reader_id=reader_id)
    if request.method == "POST":
        db = get_db()
        try:
            db.execute("DELETE FROM reader WHERE reader_id = ?", (reader_id,)); db.commit()
            flash("Читача видалено.", "ok"); return redirect(url_for("readers"))
        except sqlite3.DatabaseError as e:
            db.rollback()
            flash(f"Видалення заборонено: за читачем є записи видачі ({n}). Змініть статус на «заблокований»." if n else db_error_text(e), "err")
            return redirect(back)
    return confirm_page(f"читача {r['last_name']} {r['first_name']}", back, f"Записів видачі: {n}" + (" — видалення буде заборонено." if n else ""))

# ───────────────────────── видачі ─────────────────────────
def loan_fields(new=True):
    readers_ = [(r["reader_id"], f"{r['last_name']} {r['first_name']} ({r['card_number']})")
                for r in q("SELECT * FROM reader WHERE reader_status = 'активний' ORDER BY last_name, first_name")]
    copies = [(r["copy_id"], f"{r['inventory_number']} — {r['title']}")
              for r in q("""SELECT bc.copy_id, bc.inventory_number, b.title FROM book_copy bc JOIN book b USING (book_id)
                            WHERE bc.status = 'в наявності' ORDER BY b.title, bc.inventory_number""")]
    libs = [(r["librarian_id"], f"{r['last_name']} {r['first_name']}") for r in q("SELECT * FROM librarian ORDER BY last_name")]
    fields = [
        F("reader_id", "Читач", "select", True, readers_),
        F("copy_id", "Примірник (лише вільні)", "select", True, copies),
        F("librarian_id", "Бібліотекар", "select", True, libs),
        F("loan_kind", "Вид видачі", "select", True, [("абонемент", "абонемент"), ("читальна зала", "читальна зала")]),
        F("issue_date", "Дата видачі", "date", True, value=today()),
        F("due_date", "Повернути до", "date", True, value=(date.today() + timedelta(days=LOAN_DAYS)).isoformat(),
          hint=f"для абонемента за замовчуванням {LOAN_DAYS} днів"),
    ]
    if not new:
        fields.append(F("return_date", "Дата повернення"  , "date"))
        fields.append(F("renewals_count", "Кількість продовжень", "number"))
    fields.append(F("note", "Примітка", "textarea"))
    return fields

@app.route("/loans")
def loans():
    a = request.args
    where, p = ["1=1"], {"today": today()}
    if a.get("q"):
        where.append("contains(r.last_name || ' ' || r.first_name || ' ' || r.card_number || ' ' || b.title || ' ' || bc.inventory_number, :q)"); p["q"] = a["q"]
    st = a.get("status")
    if st == "active":
        where.append("l.return_date IS NULL")
    elif st == "overdue":
        where.append("l.return_date IS NULL AND l.due_date < :today")
    elif st == "returned":
        where.append("l.return_date IS NOT NULL")
    if a.get("kind"):
        where.append("l.loan_kind = :k"); p["k"] = a["kind"]
    if a.get("librarian"):
        where.append("l.librarian_id = :lb"); p["lb"] = a["librarian"]
    if a.get("date_from"):
        where.append("l.issue_date >= :df"); p["df"] = a["date_from"]
    if a.get("date_to"):
        where.append("l.issue_date <= :dt"); p["dt"] = a["date_to"]
    order, col, d = sort_clause({"issue": "l.issue_date", "due": "l.due_date", "reader": "r.last_name",
                                 "title": "b.title", "delay": "delay"}, "issue")
    if "sort" not in a: d = "DESC"
    rows = q(f"""SELECT l.*, r.last_name || ' ' || r.first_name AS reader, r.card_number, r.class_name, b.title, bc.inventory_number,
                 {DELAY} AS delay FROM loan l JOIN reader r USING (reader_id) JOIN book_copy bc USING (copy_id)
                 JOIN book b USING (book_id) WHERE {' AND '.join(where)} ORDER BY {order} {d}, l.loan_id DESC""", p)
    rows = [dict(r, fine=delay_fine(r["delay"], r["loan_kind"])) for r in rows]
    return render_template("loans.html", rows=rows, librarians=q("SELECT * FROM librarian ORDER BY last_name"),
                           max_renewals=MAX_RENEWALS)

@app.route("/loans/new", methods=["GET", "POST"])
def loan_new():
    fields = loan_fields(True)
    if request.method == "POST":
        data, errors = read_form(fields)
        if data.get("due_date") and data.get("issue_date") and data["due_date"] < data["issue_date"]:
            errors.append("Термін повернення не може бути раніше дати видачі.")
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                save_row("loan", "loan_id", fields, data); db.commit()
                flash("Книгу видано читачеві.", "ok"); return redirect(url_for("loans", status="active"))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    preset = request.args.get("copy_id")
    return form_page("Нова видача", fields, url_for("loans"), {"copy_id": preset} if preset else None, extra="loan", submit="Видати")

@app.route("/loans/<int:loan_id>/edit", methods=["GET", "POST"])
def loan_edit(loan_id):
    row = q1("SELECT * FROM loan WHERE loan_id = ?", (loan_id,)) or abort(404)
    fields = loan_fields(False)
    # у режимі редагування у списку мають бути поточні читач і примірник
    for f in fields:
        if f["name"] == "copy_id":
            f["options"] = [(r["copy_id"], f"{r['inventory_number']} — {r['title']}") for r in q(
                "SELECT bc.copy_id, bc.inventory_number, b.title FROM book_copy bc JOIN book b USING (book_id) WHERE bc.status = 'в наявності' OR bc.copy_id = ? ORDER BY b.title", (row["copy_id"],))]
        if f["name"] == "reader_id":
            f["options"] = [(r["reader_id"], f"{r['last_name']} {r['first_name']} ({r['card_number']})") for r in q("SELECT * FROM reader ORDER BY last_name")]
    if request.method == "POST":
        data, errors = read_form(fields)
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                if row["return_date"] is None and data["return_date"]:
                    pass  # повернення опрацює тригер
                save_row("loan", "loan_id", fields, data, loan_id); db.commit()
                flash("Запис видачі оновлено.", "ok"); return redirect(url_for("loans"))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page(f"Редагування видачі № {loan_id}", fields, url_for("loans"), row)

@app.route("/loans/<int:loan_id>/return", methods=["POST"])
def loan_return(loan_id):
    row = q1("SELECT * FROM loan WHERE loan_id = ?", (loan_id,)) or abort(404)
    db = get_db()
    if row["return_date"]:
        flash("Книгу вже повернуто.", "err")
    else:
        db.execute("UPDATE loan SET return_date = ? WHERE loan_id = ?", (max(today(), row["issue_date"]), loan_id)); db.commit()
        flash("Повернення зареєстровано, примірник знову у фонді.", "ok")
    return redirect(request.referrer or url_for("loans"))

@app.route("/loans/<int:loan_id>/renew", methods=["POST"])
def loan_renew(loan_id):
    row = q1("SELECT * FROM loan WHERE loan_id = ?", (loan_id,)) or abort(404)
    db = get_db()
    if row["return_date"]:
        flash("Книгу вже повернуто, продовження неможливе.", "err")
    elif row["loan_kind"] != "абонемент":
        flash("Продовжувати можна лише видачу на абонемент.", "err")
    elif row["renewals_count"] >= MAX_RENEWALS:
        flash(f"Досягнуто ліміт продовжень ({MAX_RENEWALS}).", "err")
    else:
        new_due = (max(date.fromisoformat(row["due_date"]), date.today()) + timedelta(days=7)).isoformat()
        db.execute("UPDATE loan SET due_date = ?, renewals_count = renewals_count + 1 WHERE loan_id = ?", (new_due, loan_id)); db.commit()
        flash(f"Термін продовжено до {new_due}.", "ok")
    return redirect(request.referrer or url_for("loans"))

@app.route("/loans/<int:loan_id>/delete", methods=["GET", "POST"])
def loan_delete(loan_id):
    row = q1("SELECT l.*, b.title FROM loan l JOIN book_copy USING (copy_id) JOIN book b USING (book_id) WHERE loan_id = ?", (loan_id,)) or abort(404)
    if request.method == "POST":
        db = get_db(); db.execute("DELETE FROM loan WHERE loan_id = ?", (loan_id,)); db.commit()
        flash("Запис видачі видалено.", "ok"); return redirect(url_for("loans"))
    return confirm_page(f"запис видачі № {loan_id} («{row['title']}»)", url_for("loans"),
                        "Видачу ще не закрито: примірник буде повернуто у фонд." if row["return_date"] is None else None)

# ───────────────────────── довідники (спрощене редагування) ─────────────────────────
DICTS = {
    "author": dict(title="Автори", pk="author_id", cols=[("last_name", "Прізвище"), ("first_name", "Ім’я"), ("middle_name", "По батькові"), ("birth_year", "Рік народження"), ("country", "Країна")],
                   fields=lambda: [F("last_name", "Прізвище", required=True), F("first_name", "Ім’я", required=True), F("middle_name", "По батькові"),
                                   F("birth_year", "Рік народження", "number"), F("country", "Країна", required=True)], order="last_name"),
    "publisher": dict(title="Видавництва", pk="publisher_id", cols=[("publisher_name", "Назва"), ("city", "Місто"), ("phone", "Телефон"), ("email", "E-mail")],
                      fields=lambda: [F("publisher_name", "Назва", required=True), F("city", "Місто", required=True), F("phone", "Телефон"), F("email", "E-mail")], order="publisher_name"),
    "category": dict(title="Категорії", pk="category_id", cols=[("category_name", "Назва"), ("udc_code", "Індекс УДК"), ("description", "Опис")],
                     fields=lambda: [F("category_name", "Назва", required=True), F("udc_code", "Індекс УДК", required=True), F("description", "Опис", "textarea")], order="category_name"),
    "librarian": dict(title="Бібліотекарі", pk="librarian_id", cols=[("last_name", "Прізвище"), ("first_name", "Ім’я"), ("middle_name", "По батькові"), ("position", "Посада"), ("phone", "Телефон"), ("hire_date", "Прийнято")],
                      fields=lambda: [F("last_name", "Прізвище", required=True), F("first_name", "Ім’я", required=True), F("middle_name", "По батькові"),
                                      F("position", "Посада", required=True), F("phone", "Телефон"), F("hire_date", "Дата прийняття", "date", True)], order="last_name"),
}

def dict_cfg(name):
    return DICTS.get(name) or abort(404)

@app.route("/dict/<name>")
def dict_list(name):
    c = dict_cfg(name)
    rows = q(f"SELECT * FROM {name} ORDER BY {c['order']}")
    return render_template("dict.html", name=name, c=c, rows=rows)

@app.route("/dict/<name>/new", methods=["GET", "POST"])
@app.route("/dict/<name>/<int:row_id>/edit", methods=["GET", "POST"])
def dict_edit(name, row_id=None):
    c = dict_cfg(name); fields = c["fields"]()
    row = q1(f"SELECT * FROM {name} WHERE {c['pk']} = ?", (row_id,)) if row_id else None
    if row_id and not row: abort(404)
    if request.method == "POST":
        data, errors = read_form(fields)
        for e in errors: flash(e, "err")
        if not errors:
            db = get_db()
            try:
                save_row(name, c["pk"], fields, data, row_id); db.commit()
                flash("Запис збережено.", "ok"); return redirect(url_for("dict_list", name=name))
            except sqlite3.DatabaseError as e:
                db.rollback(); flash(db_error_text(e), "err")
    return form_page(("Редагування: " if row_id else "Новий запис: ") + c["title"], fields, url_for("dict_list", name=name), row)

@app.route("/dict/<name>/<int:row_id>/delete", methods=["GET", "POST"])
def dict_delete(name, row_id):
    c = dict_cfg(name)
    row = q1(f"SELECT * FROM {name} WHERE {c['pk']} = ?", (row_id,)) or abort(404)
    back = url_for("dict_list", name=name)
    if request.method == "POST":
        db = get_db()
        try:
            db.execute(f"DELETE FROM {name} WHERE {c['pk']} = ?", (row_id,)); db.commit()
            flash("Запис видалено.", "ok")
        except sqlite3.DatabaseError as e:
            db.rollback(); flash("Видалення заборонено: на запис посилаються інші дані (книги, видачі). " + ("" if "FOREIGN" in str(e) else str(e)), "err")
        return redirect(back)
    return confirm_page(f"запис довідника «{c['title']}» № {row_id}", back)

# ───────────────────────── редактор запитів (лабораторна робота № 2) ─────────────────────────
QUERY_ROW_LIMIT = 500
QUERY_DEFAULT = "SELECT"

def readonly_db():
    """Окреме з’єднання лише для читання: редактор не може змінити дані."""
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only = ON")
    return db

def check_select(text):
    """Дозволено один оператор SELECT (або WITH ... SELECT). Повертає текст помилки або None."""
    sql = (text or "").strip().rstrip(";").strip()
    if not sql:
        return "Введіть текст запиту."
    if ";" in sql:
        return "Дозволено виконувати лише один оператор за раз."
    if sql.split(None, 1)[0].upper() not in ("SELECT", "WITH"):
        return "Редактор виконує лише запити на вибірку (оператор SELECT)."
    return None

@app.route("/query", methods=["GET", "POST"])
def query_editor():
    sql = request.form.get("sql", QUERY_DEFAULT) if request.method == "POST" else QUERY_DEFAULT
    if request.form.get("action") == "clear":          # кнопка «Очистити»
        return render_template("query.html", sql=QUERY_DEFAULT, cols=None, rows=None, error=None, limit=QUERY_ROW_LIMIT)
    cols = rows = error = None
    truncated = False
    if request.method == "POST":                        # кнопка «Виконати»
        error = check_select(sql)
        if not error:
            db = readonly_db()
            try:
                db.create_function("contains", 2, lambda t, x: 1 if x.lower() in (t or "").lower() else 0)
                cur = db.execute(sql.strip().rstrip(";"))
                cols = [d[0] for d in cur.description]
                rows = cur.fetchmany(QUERY_ROW_LIMIT + 1)
                truncated = len(rows) > QUERY_ROW_LIMIT
                rows = rows[:QUERY_ROW_LIMIT]
            except sqlite3.Error as e:
                error = "Помилка виконання запиту: " + str(e)
            finally:
                db.close()
    return render_template("query.html", sql=sql, cols=cols, rows=rows, error=error, limit=QUERY_ROW_LIMIT, truncated=truncated)

# ───────────────────────── статистика ─────────────────────────
STAT_FUND = """
SELECT c.category_name AS категорія, COUNT(DISTINCT b.book_id) AS назв,
       COUNT(bc.copy_id) AS примірників,
       SUM(bc.status = 'в наявності') AS в_наявності, SUM(bc.status = 'видано') AS видано, SUM(bc.status = 'списано') AS списано,
       ROUND(COALESCE(SUM(CASE WHEN bc.status <> 'списано' THEN bc.price END), 0), 2) AS вартість_фонду
FROM category c LEFT JOIN book b USING (category_id) LEFT JOIN book_copy bc USING (book_id)
GROUP BY c.category_id ORDER BY примірників DESC"""

STAT_TOP = """
SELECT місце, назва, автори, видач, читачів FROM (
    SELECT b.title AS назва,
           COALESCE((SELECT group_concat(au.last_name, ', ') FROM book_author ba JOIN author au USING (author_id)
                     WHERE ba.book_id = b.book_id), '—') AS автори,
           COUNT(l.loan_id) AS видач, COUNT(DISTINCT l.reader_id) AS читачів,
           RANK() OVER (ORDER BY COUNT(l.loan_id) DESC) AS місце
    FROM loan l JOIN book_copy bc USING (copy_id) JOIN book b USING (book_id)
    WHERE l.issue_date BETWEEN :df AND :dt
    GROUP BY b.book_id)
WHERE місце <= 10 ORDER BY місце, назва"""

STAT_DEBT = f"""
SELECT r.last_name || ' ' || r.first_name AS читач, COALESCE(r.class_name, r.reader_type) AS клас, b.title AS книга, bc.inventory_number AS інв_номер,
       l.issue_date AS видано, l.due_date AS повернути_до,
       CAST(julianday(:today) - julianday(l.due_date) AS INTEGER) AS днів_прострочення
FROM loan l JOIN reader r USING (reader_id) JOIN book_copy bc USING (copy_id) JOIN book b USING (book_id)
WHERE l.return_date IS NULL AND l.due_date < :today ORDER BY днів_прострочення DESC"""

STAT_CLASS = """
SELECT r.class_name AS клас, COUNT(DISTINCT r.reader_id) AS читачів, COUNT(l.loan_id) AS видач,
       ROUND(1.0 * COUNT(l.loan_id) / COUNT(DISTINCT r.reader_id), 2) AS видач_на_читача,
       SUM(l.return_date IS NULL) AS на_руках
FROM reader r LEFT JOIN loan l ON l.reader_id = r.reader_id AND l.issue_date BETWEEN :df AND :dt
WHERE r.reader_type = 'учень' GROUP BY r.class_name ORDER BY r.class_name"""

STAT_YEAR = """
SELECT substr(acquisition_date, 1, 4) AS рік, COUNT(*) AS надійшло, ROUND(SUM(price), 2) AS сума_грн,
       SUM(status = 'списано') AS з_них_списано, MIN(price) AS мін_ціна, MAX(price) AS макс_ціна, ROUND(AVG(price), 2) AS середня_ціна
FROM book_copy GROUP BY рік ORDER BY рік"""

def run_stats(df, dt):
    p = {"df": df, "dt": dt, "today": today()}
    return [
        ("Стан бібліотечного фонду за категоріями", "Кількість назв і примірників, їх стан та вартість фонду (без списаних)", q(STAT_FUND)),
        (f"Книги, що посідають перші 10 місць за кількістю видач ({df} — {dt})", "Книги з однаковою кількістю видач мають однакове місце, тому за рівності на межі десятого місця показано всі такі книги", q(STAT_TOP, p)),
        ("Боржники: прострочені видачі", "Відкриті видачі, термін повернення яких минув", q(STAT_DEBT, p)),
        (f"Читацька активність за класами ({df} — {dt})", "Кількість читачів, видач та середнє навантаження", q(STAT_CLASS, p)),
        ("Надходження примірників за роками", "Кількість, сума та ціни надходжень", q(STAT_YEAR)),
    ]

@app.route("/stats")
def stats():
    df = request.args.get("date_from") or "2026-09-01"
    dt = request.args.get("date_to") or today()
    return render_template("stats.html", blocks=run_stats(df, dt), df=df, dt=dt)

# ───────────────────────── звіти PDF ─────────────────────────
def pdf_setup():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    base = "/usr/share/fonts/truetype/dejavu/"
    cand = [(os.path.join(BASE, "static", "fonts"), "DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf"), (base, "DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf")]
    for d, n, b in cand:
        if os.path.exists(os.path.join(d, n)):
            pdfmetrics.registerFont(TTFont("DV", os.path.join(d, n))); pdfmetrics.registerFont(TTFont("DV-B", os.path.join(d, b)))
            return
    raise RuntimeError("Не знайдено шрифт з кирилицею (DejaVuSerif.ttf)")

def pdf_doc(title, subtitle, header, rows, widths, landscape_mode=False):
    pdf_setup()
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4) if landscape_mode else A4, leftMargin=1.5*cm, rightMargin=1.5*cm, topMargin=1.5*cm, bottomMargin=1.5*cm, title=title)
    h = ParagraphStyle("h", fontName="DV-B", fontSize=14, leading=18, alignment=1)
    s = ParagraphStyle("s", fontName="DV", fontSize=10, leading=14)
    c = ParagraphStyle("c", fontName="DV", fontSize=8.5, leading=11)
    t = Table([header] + [[Paragraph(str(x), c) for x in r] for r in rows], colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, 0), "DV-B"), ("FONTSIZE", (0, 0), (-1, 0), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6ecf2")),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([Paragraph(title, h), Spacer(1, 6), Paragraph(subtitle, s), Spacer(1, 10), t,
               Spacer(1, 24), Paragraph("Бібліотекар ______________________ &nbsp;&nbsp;&nbsp; Дата " + date.today().strftime("%d.%m.%Y"), s)])
    buf.seek(0)
    return buf

@app.route("/reports")
def reports():
    return render_template("reports.html", readers=q("SELECT reader_id, last_name, first_name, card_number FROM reader ORDER BY last_name"))

@app.route("/reports/debtors.pdf")
def report_debtors():
    rows = q(STAT_DEBT, {"today": today()})
    data = [[i, r["читач"], r["клас"], r["книга"], r["інв_номер"], r["видано"], r["повернути_до"], r["днів_прострочення"],
             f"{delay_fine(r['днів_прострочення']):.2f}"] for i, r in enumerate(rows, 1)]
    buf = pdf_doc("Список боржників", f"Станом на {date.today().strftime('%d.%m.%Y')}. Усього прострочених видач: {len(rows)}",
                  ["№", "Читач", "Клас", "Книга", "Інв. №", "Видано", "Повернути до", "Днів", "Штраф, грн"], data,
                  [0.8, 3.6, 1.4, 5.6, 2.2, 2.2, 2.4, 1.1, 1.9], True)
    return send_file(buf, mimetype="application/pdf", download_name="debtors.pdf")

@app.route("/reports/reader/<int:reader_id>.pdf")
def report_reader(reader_id):
    r = q1("SELECT * FROM reader WHERE reader_id = ?", (reader_id,)) or abort(404)
    rows = q(f"""SELECT b.title, bc.inventory_number, l.issue_date, l.due_date, l.return_date, l.loan_kind, {DELAY} AS delay
                 FROM loan l JOIN book_copy bc USING (copy_id) JOIN book b USING (book_id)
                 WHERE l.reader_id = :rid ORDER BY l.issue_date""", {"rid": reader_id, "today": today()})
    data = [[i, x["title"], x["inventory_number"], x["issue_date"], x["due_date"], x["return_date"] or "на руках", x["loan_kind"]] for i, x in enumerate(rows, 1)]
    sub = f"{r['last_name']} {r['first_name']} {r['middle_name'] or ''}. Квиток № {r['card_number']}. " + (f"Клас: {r['class_name']}." if r["class_name"] else r["reader_type"].capitalize() + ".")
    buf = pdf_doc("Читацький формуляр", sub, ["№", "Книга", "Інв. №", "Видано", "Повернути до", "Повернено", "Вид"], data, [0.8, 6.2, 2.2, 2.2, 2.4, 2.2, 2.2])
    return send_file(buf, mimetype="application/pdf", download_name=f"formular_{reader_id}.pdf")

if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db()
    app.run(debug=True)
