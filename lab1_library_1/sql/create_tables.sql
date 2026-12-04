-- Лабораторна робота №1. ІС «Шкільна бібліотека» (фрагмент фізичної моделі: 3 таблиці)
-- СУБД: SQLite 3. Виконання: sqlite3 library_lab1.db < sql/create_tables.sql
PRAGMA foreign_keys = ON;

-- 1. Довідник «Категорії фонду»
CREATE TABLE category (
    category_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    category_name TEXT NOT NULL UNIQUE,
    udc_code      TEXT NOT NULL,
    description   TEXT
);

-- 2. Таблиця «Книги» (бібліографічні записи); категорія : книги = 1 : n
CREATE TABLE book (
    book_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT    NOT NULL,
    isbn              TEXT    UNIQUE,
    publication_year  INTEGER NOT NULL
        CONSTRAINT ck_book_year  CHECK (publication_year BETWEEN 1500 AND 2100),
    page_count        INTEGER NOT NULL
        CONSTRAINT ck_book_pages CHECK (page_count > 0),
    language          TEXT    NOT NULL DEFAULT 'українська',
    recommended_grade TEXT,
    category_id       INTEGER NOT NULL
        REFERENCES category (category_id) ON DELETE RESTRICT ON UPDATE CASCADE
);

-- 3. Таблиця «Примірники»; книга : примірники = 1 : n
CREATE TABLE book_copy (
    copy_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_number TEXT    NOT NULL UNIQUE,
    book_id          INTEGER NOT NULL
        REFERENCES book (book_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    acquisition_date TEXT    NOT NULL,
    price            REAL    NOT NULL
        CONSTRAINT ck_copy_price CHECK (price >= 0),
    condition        TEXT    NOT NULL DEFAULT 'хороша'
        CONSTRAINT ck_copy_condition CHECK (condition IN ('нова', 'хороша', 'задовільна', 'зношена')),
    shelf_code       TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'в наявності'
        CONSTRAINT ck_copy_status CHECK (status IN ('в наявності', 'видано', 'списано'))
);

CREATE INDEX idx_book_category ON book (category_id);
CREATE INDEX idx_copy_book     ON book_copy (book_id);
