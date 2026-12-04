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

# 6. ЛР5: пошук виділяє (а не відсіює), фільтрація відсіює, діапазони та списки працюють
html = c.get("/books?q=кОбЗ").get_data(as_text=True)
total_rows = c.get("/books").get_data(as_text=True).count("<tr class=")
check("пошук не відсіює рядки (усі книги лишаються в таблиці)", html.count("<tr class=") == total_rows)
check("пошук виділяє збіг кольором (рядок hit + <mark>)", 'class="hit"' in html and "<mark>" in html)
check("пошук за частковою інформацією (автор)", 'class="hit"' in c.get("/books?q=шевч").get_data(as_text=True))
check("запит без збігів нічого не виділяє", 'class="hit"' not in c.get("/books?q=яяяяяя").get_data(as_text=True))
check("введений текст екранується (захист від XSS)", "<script>alert(1)" not in c.get("/books?q=<script>alert(1)</script>").get_data(as_text=True))
f1 = c.get("/books?category=1").get_data(as_text=True).count("<tr class=")
f2 = c.get("/books?category=1&category=2").get_data(as_text=True).count("<tr class=")
check("фільтр зі списку: одна категорія відсіює рядки", 0 < f1 < total_rows)
check("фільтр зі списку: дві категорії дають не менше за одну", f2 >= f1)
yr = c.get("/books?year_from=2015&year_to=2020").get_data(as_text=True)
years = [int(x) for x in re.findall(r'<td>(\d{4})</td>\s*<td>', yr)]
check("діапазон років: усі показані книги в межах 2015–2020", years and all(2015 <= y <= 2020 for y in years))
check("некоректне значення діапазону ігнорується", c.get("/books?year_from=abc").status_code == 200)
ages = c.get("/readers?age_from=12&age_to=13").get_data(as_text=True)
vals = [int(x) for x in re.findall(r'<td class="num">(\d+)</td><td>', ages)]
check("діапазон віку читачів: усі показані мають 12–13 років", vals and all(12 <= v <= 13 for v in vals))
check("фільтр за категорією читача (список)", c.get("/readers?type=вчитель").get_data(as_text=True).count("<tr class=") < c.get("/readers").get_data(as_text=True).count("<tr class="))
check("сортування за роком у спадному порядку", c.get("/books?sort=year&dir=desc").status_code == 200 and "▼" in c.get("/books?sort=year&dir=desc").get_data(as_text=True))
check("сортування за довільним полем не ламає запит (білий список)", c.get("/books?sort=1;DROP TABLE book").status_code == 200 and db("SELECT COUNT(*) n FROM book")[0]["n"] > 0)

print(f"\nУсього перевірок пройдено: {ok}")
shutil.rmtree(tmp)
