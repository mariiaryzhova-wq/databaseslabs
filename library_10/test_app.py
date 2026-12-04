"""Автоматичні тести ключових сценаріїв ІС «Шкільна бібліотека» (python test_app.py)."""
import os, re, sqlite3, shutil, tempfile
import app as A

tmp = tempfile.mkdtemp(); A.DB_PATH = os.path.join(tmp, "t.db"); A.init_db()
c = A.app.test_client()
def db(sql, a=()):
    d = sqlite3.connect(A.DB_PATH); d.row_factory = sqlite3.Row; r = d.execute(sql, a).fetchall(); d.close(); return r
ok = 0
def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name); assert cond, name; ok += 1

# 1. усі сторінки відкриваються
for u in ["/", "/books", "/books?q=кобзар", "/books?q=ШЕВЧЕНКО&available=1&category=1&year_from=2015&year_to=2020&sort=year&dir=desc",
          "/books/1", "/books/new", "/books/1/edit", "/readers", "/readers?has_debt=1&class_name=7-А", "/readers/1", "/readers/new",
          "/loans", "/loans?status=overdue&sort=delay&dir=desc", "/loans?q=Бондаренко&date_from=2026-09-01", "/loans/new",
          "/dict/author", "/dict/publisher", "/dict/category", "/dict/librarian", "/dict/author/new", "/stats", "/reports",
          "/reports/debtors.pdf", "/reports/reader/1.pdf"]:
    r = c.get(u); check(f"GET {u} -> {r.status_code}", r.status_code == 200)
check("PDF-звіт має заголовок %PDF", c.get("/reports/debtors.pdf").data[:4] == b"%PDF")
check("пошук без урахування регістру кирилиці", "Кобзар" in c.get("/books?q=кОБЗАР").get_data(as_text=True))

# 2. видалення книги з примірниками заборонене
c.post("/books/1/delete", follow_redirects=True)
check("книга з примірниками не видаляється", db("SELECT COUNT(*) n FROM book WHERE book_id=1")[0]["n"] == 1)

# 3. повний цикл: нова книга -> примірник -> видача -> продовження -> повернення
r = c.post("/books/new", data=dict(title="Тестова книга", authors=["1", "2"], isbn="978-0-00-000000-0", publication_year="2024", page_count="100",
           language="українська", publisher_id="1", category_id="1"), follow_redirects=False)
bid = int(re.search(r"/books/(\d+)", r.headers["Location"]).group(1))
check("книгу створено з двома авторами", db("SELECT COUNT(*) n FROM book_author WHERE book_id=?", (bid,))[0]["n"] == 2)
c.post(f"/books/{bid}/copies/new", data=dict(inventory_number="Б-999999", acquisition_date="2026-11-01", acquisition_source="закупівля",
       price="150", condition="нова", shelf_code="У-9.01"))
cid = db("SELECT copy_id FROM book_copy WHERE inventory_number='Б-999999'")[0]["copy_id"]
c.post("/loans/new", data=dict(reader_id="6", copy_id=str(cid), librarian_id="1", loan_kind="абонемент", issue_date="2026-11-07", due_date="2026-11-21"))
check("після видачі примірник «видано»", db("SELECT status FROM book_copy WHERE copy_id=?", (cid,))[0]["status"] == "видано")
lid = db("SELECT loan_id FROM loan WHERE copy_id=? AND return_date IS NULL", (cid,))[0]["loan_id"]
r = c.post("/loans/new", data=dict(reader_id="7", copy_id=str(cid), librarian_id="1", loan_kind="абонемент", issue_date="2026-11-07", due_date="2026-11-21"))
check("повторна видача зайнятого примірника відхилена", b"flash err" in r.data)
c.post(f"/copies/{cid}/writeoff", data=dict(write_off_date="2026-11-07", write_off_reason="зношеність"))
check("списати виданий примірник неможливо", db("SELECT status FROM book_copy WHERE copy_id=?", (cid,))[0]["status"] == "видано")
c.post(f"/loans/{lid}/renew")
check("продовження збільшує термін і лічильник", db("SELECT renewals_count n FROM loan WHERE loan_id=?", (lid,))[0]["n"] == 1)
c.post(f"/loans/{lid}/return")
check("після повернення примірник «в наявності»", db("SELECT status FROM book_copy WHERE copy_id=?", (cid,))[0]["status"] == "в наявності")
c.post(f"/copies/{cid}/delete")
check("примірник з історією видач не видаляється", db("SELECT COUNT(*) n FROM book_copy WHERE copy_id=?", (cid,))[0]["n"] == 1)

# 4. ліміт 5 книг і заблокований читач
rid = 13
free = [r["copy_id"] for r in db("SELECT copy_id FROM book_copy WHERE status='в наявності' LIMIT 8")]
n_before = db("SELECT COUNT(*) n FROM loan WHERE reader_id=? AND return_date IS NULL", (rid,))[0]["n"]
for cp in free:
    c.post("/loans/new", data=dict(reader_id=str(rid), copy_id=str(cp), librarian_id="1", loan_kind="абонемент", issue_date="2026-11-07", due_date="2026-11-21"))
check("ліміт 5 книг на руках діє", db("SELECT COUNT(*) n FROM loan WHERE reader_id=? AND return_date IS NULL", (rid,))[0]["n"] == 5)
r = c.post("/loans/new", data=dict(reader_id="32", copy_id=str(db("SELECT copy_id FROM book_copy WHERE status='в наявності' LIMIT 1")[0]["copy_id"]),
           librarian_id="1", loan_kind="абонемент", issue_date="2026-11-07", due_date="2026-11-21"))
check("заблокованому читачу видача неможлива", db("SELECT COUNT(*) n FROM loan WHERE reader_id=32 AND return_date IS NULL")[0]["n"] == 0)

# 5. довідники: посилальна цілісність
c.post("/dict/publisher/1/delete")
check("видавництво з книгами не видаляється", db("SELECT COUNT(*) n FROM publisher WHERE publisher_id=1")[0]["n"] == 1)
c.post("/dict/author/new", data=dict(last_name="Тест", first_name="Автор", country="Україна"))
check("довідник: додавання автора", db("SELECT COUNT(*) n FROM author WHERE last_name='Тест'")[0]["n"] == 1)
c.post("/readers/new", data=dict(card_number="ЧБ-9999", last_name="Новий", first_name="Учень", birth_date="2013-05-05", reader_type="учень", registration_date="2026-11-07", reader_status="активний"))
check("учень без класу не зберігається", db("SELECT COUNT(*) n FROM reader WHERE card_number='ЧБ-9999'")[0]["n"] == 0)
# 6. редактор запитів (лабораторна робота № 2)
def qe(sql): return c.post("/query", data=dict(sql=sql, action="run")).get_data(as_text=True)
t = qe("SELECT * FROM publisher")
check("редактор: SELECT повертає таблицю", "Рядків: 6" in t and "Ранок" in t)
t = qe("SELECT DISTINCT city FROM publisher")
check("редактор: DISTINCT прибирає дублікати", "Рядків: 3" in t)
t = qe("SELECT p.publisher_name, COUNT(b.book_id) FROM publisher p JOIN book b ON b.publisher_id = p.publisher_id GROUP BY p.publisher_id HAVING COUNT(b.book_id) > 3")
check("редактор: JOIN + GROUP BY + HAVING", "Рядків: 5" in t)
n_books = db("SELECT COUNT(*) n FROM book")[0]["n"]
t = qe("DELETE FROM book")
check("редактор: DELETE відхиляється", "лише запити на вибірку" in t and db("SELECT COUNT(*) n FROM book")[0]["n"] == n_books)
t = qe("SELECT 1; DELETE FROM book")
check("редактор: кілька операторів заборонені", "лише один оператор" in t and db("SELECT COUNT(*) n FROM book")[0]["n"] == n_books)
t = qe("SELECT * FROM books")
check("редактор: помилка запиту показується повідомленням", "no such table" in t)
t = c.post("/query", data=dict(sql="SELECT 2", action="clear")).get_data(as_text=True)
check("редактор: кнопка Clear повертає SELECT", ">SELECT</textarea>" in t and "SELECT 2" not in t)

# 7. випадаючі списки форми одразу бачать нові довідникові записи; порожні значення не проходять
c.post("/dict/publisher/new", data=dict(publisher_name="Нове видавництво", city="Харків"))
check("новий запис довідника одразу з’являється у списку форми", "Нове видавництво" in c.get("/books/new").get_data(as_text=True))
n = db("SELECT COUNT(*) n FROM book")[0]["n"]
c.post("/books/new", data=dict(title="", publication_year="", page_count="", language="українська", publisher_id="", category_id=""))
check("порожні обов’язкові поля не зберігаються", db("SELECT COUNT(*) n FROM book")[0]["n"] == n)

print(f"\nУсього перевірок пройдено: {ok}")
shutil.rmtree(tmp)
