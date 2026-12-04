-- ІС «Шкільна бібліотека». Фізична модель БД (SQLite 3)
PRAGMA foreign_keys = ON;

CREATE TABLE category (
    category_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    category_name TEXT NOT NULL UNIQUE,
    udc_code      TEXT NOT NULL,
    description   TEXT
);

CREATE TABLE publisher (
    publisher_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    publisher_name TEXT NOT NULL UNIQUE,
    city           TEXT NOT NULL,
    phone          TEXT,
    email          TEXT
);

CREATE TABLE author (
    author_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    last_name   TEXT NOT NULL,
    first_name  TEXT NOT NULL,
    middle_name TEXT,
    birth_year  INTEGER CHECK (birth_year BETWEEN 1000 AND 2100),
    country     TEXT NOT NULL
);

CREATE TABLE book (
    book_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT NOT NULL,
    isbn              TEXT UNIQUE,
    publication_year  INTEGER NOT NULL CHECK (publication_year BETWEEN 1500 AND 2100),
    page_count        INTEGER NOT NULL CHECK (page_count > 0),
    language          TEXT NOT NULL DEFAULT 'українська',
    recommended_grade TEXT,
    annotation        TEXT,
    publisher_id      INTEGER NOT NULL
        REFERENCES publisher (publisher_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    category_id       INTEGER NOT NULL
        REFERENCES category (category_id) ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE book_author (
    book_id      INTEGER NOT NULL
        REFERENCES book (book_id) ON DELETE CASCADE ON UPDATE CASCADE,
    author_id    INTEGER NOT NULL
        REFERENCES author (author_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    author_order INTEGER NOT NULL DEFAULT 1 CHECK (author_order >= 1),
    PRIMARY KEY (book_id, author_id)
);

CREATE TABLE book_copy (
    copy_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_number   TEXT NOT NULL UNIQUE,
    book_id            INTEGER NOT NULL
        REFERENCES book (book_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    acquisition_date   TEXT NOT NULL,
    acquisition_source TEXT NOT NULL DEFAULT 'закупівля'
        CHECK (acquisition_source IN ('закупівля', 'дарунок', 'державне замовлення', 'заміна втраченої')),
    price              REAL NOT NULL CHECK (price >= 0),
    condition          TEXT NOT NULL DEFAULT 'хороша'
        CHECK (condition IN ('нова', 'хороша', 'задовільна', 'зношена')),
    shelf_code         TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'в наявності'
        CHECK (status IN ('в наявності', 'видано', 'списано')),
    write_off_date     TEXT,
    write_off_reason   TEXT,
    CHECK (status <> 'списано' OR write_off_date IS NOT NULL)
);

CREATE TABLE reader (
    reader_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    card_number       TEXT NOT NULL UNIQUE,
    last_name         TEXT NOT NULL,
    first_name        TEXT NOT NULL,
    middle_name       TEXT,
    birth_date        TEXT NOT NULL,
    reader_type       TEXT NOT NULL DEFAULT 'учень'
        CHECK (reader_type IN ('учень', 'вчитель', 'працівник')),
    class_name        TEXT,
    phone             TEXT,
    registration_date TEXT NOT NULL,
    reader_status     TEXT NOT NULL DEFAULT 'активний'
        CHECK (reader_status IN ('активний', 'заблокований')),
    CHECK (reader_type <> 'учень' OR class_name IS NOT NULL)
);

CREATE TABLE librarian (
    librarian_id INTEGER PRIMARY KEY AUTOINCREMENT,
    last_name    TEXT NOT NULL,
    first_name   TEXT NOT NULL,
    middle_name  TEXT,
    position     TEXT NOT NULL,
    phone        TEXT,
    hire_date    TEXT NOT NULL
);

CREATE TABLE loan (
    loan_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    copy_id        INTEGER NOT NULL
        REFERENCES book_copy (copy_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    reader_id      INTEGER NOT NULL
        REFERENCES reader (reader_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    librarian_id   INTEGER NOT NULL
        REFERENCES librarian (librarian_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    issue_date     TEXT NOT NULL,
    due_date       TEXT NOT NULL,
    return_date    TEXT,
    renewals_count INTEGER NOT NULL DEFAULT 0 CHECK (renewals_count BETWEEN 0 AND 3),
    loan_kind      TEXT NOT NULL DEFAULT 'абонемент'
        CHECK (loan_kind IN ('абонемент', 'читальна зала')),
    note           TEXT,
    CHECK (due_date >= issue_date),
    CHECK (return_date IS NULL OR return_date >= issue_date)
);

-- Індекси для пришвидшення пошуку та статистичних запитів
CREATE INDEX idx_book_title        ON book (title);
CREATE INDEX idx_book_category     ON book (category_id);
CREATE INDEX idx_copy_book         ON book_copy (book_id);
CREATE INDEX idx_copy_status       ON book_copy (status);
CREATE INDEX idx_reader_last_name  ON reader (last_name);
CREATE INDEX idx_loan_reader       ON loan (reader_id);
CREATE INDEX idx_loan_copy         ON loan (copy_id);
CREATE INDEX idx_loan_open         ON loan (return_date, due_date);

-- Бізнес-правила на рівні БД
-- 1) видати можна лише вільний примірник, лише активному читачеві, не більше 5 книг одночасно
CREATE TRIGGER trg_loan_before_insert
BEFORE INSERT ON loan
WHEN NEW.return_date IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Примірник недоступний для видачі')
    WHERE (SELECT status FROM book_copy WHERE copy_id = NEW.copy_id) <> 'в наявності';
    SELECT RAISE(ABORT, 'Читач заблокований')
    WHERE (SELECT reader_status FROM reader WHERE reader_id = NEW.reader_id) <> 'активний';
    SELECT RAISE(ABORT, 'Перевищено ліміт: не більше 5 книг на руках')
    WHERE (SELECT COUNT(*) FROM loan
           WHERE reader_id = NEW.reader_id AND return_date IS NULL) >= 5;
END;

-- 2) після видачі примірник отримує статус «видано»
CREATE TRIGGER trg_loan_after_insert
AFTER INSERT ON loan
WHEN NEW.return_date IS NULL
BEGIN
    UPDATE book_copy SET status = 'видано' WHERE copy_id = NEW.copy_id;
END;

-- 3) після повернення примірник знову стає доступним
CREATE TRIGGER trg_loan_after_return
AFTER UPDATE OF return_date ON loan
WHEN OLD.return_date IS NULL AND NEW.return_date IS NOT NULL
BEGIN
    UPDATE book_copy SET status = 'в наявності'
    WHERE copy_id = NEW.copy_id AND status = 'видано';
END;

-- 4) видалення відкритої видачі повертає примірник у фонд
CREATE TRIGGER trg_loan_after_delete
AFTER DELETE ON loan
WHEN OLD.return_date IS NULL
BEGIN
    UPDATE book_copy SET status = 'в наявності'
    WHERE copy_id = OLD.copy_id AND status = 'видано';
END;

-- 5) не можна списати примірник, який перебуває на руках у читача
CREATE TRIGGER trg_copy_write_off
BEFORE UPDATE OF status ON book_copy
WHEN NEW.status = 'списано' AND OLD.status = 'видано'
BEGIN
    SELECT RAISE(ABORT, 'Неможливо списати примірник, який видано читачеві');
END;
