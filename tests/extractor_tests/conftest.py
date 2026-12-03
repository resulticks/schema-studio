import os
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture(scope="session", autouse=True)
def _output_dir(tmp_path_factory):
    os.environ["SCHEMA_EXTRACTOR_OUTPUT_DIR"] = str(tmp_path_factory.mktemp("out"))


@pytest.fixture()
def sqlite_db(tmp_path) -> Path:
    path = tmp_path / "shop.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            name TEXT,
            tier TEXT DEFAULT 'basic' CHECK (tier IN ('basic','gold'))
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            total NUMERIC(12,2) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX ix_orders_customer ON orders(customer_id, created_at);
        CREATE TABLE order_items (
            order_id INTEGER REFERENCES orders(id),
            line_no INTEGER,
            sku VARCHAR(40),
            PRIMARY KEY (order_id, line_no)
        );
        CREATE VIEW v_customer_totals AS
            SELECT c.id, c.email, SUM(o.total) AS total FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.id;
    """)
    con.close()
    return path
