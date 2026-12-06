"""SQLite store with made-up sample data for a small multi-channel shop.

Everything here is fictional. The seed deliberately contains a handful of
operational problems (oversell risk, an unmapped marketplace SKU, a 3PL
address exception, a stale stock reservation) for the agent to find.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("COMMERCE_OPS_DB", Path(__file__).resolve().parents[2] / "data" / "shop.db"))

SCHEMA = """
CREATE TABLE products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE inventory (
    sku TEXT NOT NULL REFERENCES products(sku),
    warehouse TEXT NOT NULL,
    on_hand INTEGER NOT NULL,
    reserved INTEGER NOT NULL,
    PRIMARY KEY (sku, warehouse)
);
CREATE TABLE listings (
    channel TEXT NOT NULL,
    channel_sku TEXT NOT NULL,
    listed_quantity INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (channel, channel_sku)
);
CREATE TABLE sku_mappings (
    channel TEXT NOT NULL,
    channel_sku TEXT NOT NULL,
    sku TEXT NOT NULL REFERENCES products(sku),
    PRIMARY KEY (channel, channel_sku)
);
CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,            -- paid | sent_to_3pl | shipped | on_hold | cancelled
    hold_reason TEXT,
    created_at TEXT NOT NULL,
    ship_to_city TEXT NOT NULL
);
CREATE TABLE order_items (
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    channel_sku TEXT NOT NULL,
    quantity INTEGER NOT NULL
);
CREATE TABLE reservations (
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    warehouse TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    PRIMARY KEY (order_id, sku, warehouse)
);
CREATE TABLE shipments (
    order_id TEXT PRIMARY KEY REFERENCES orders(order_id),
    tpl_reference TEXT NOT NULL,
    status TEXT NOT NULL,            -- label_created | in_transit | delivered | exception
    exception_code TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def connect(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def seed(path: Path | str = DEFAULT_DB) -> Path:
    """(Re)create the database with fresh sample data. Timestamps are relative to now."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    t = now()
    conn = connect(path)
    with conn:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO products VALUES (?, ?)",
            [
                ("MUG-BLK-12", "Ceramic mug, black, 12 oz"),
                ("TOTE-NAT", "Canvas tote bag, natural"),
                ("CAND-LAV", "Soy candle, lavender"),
                ("NOTE-A5", "Dot-grid notebook, A5"),
            ],
        )
        conn.executemany(
            "INSERT INTO inventory VALUES (?, ?, ?, ?)",
            [
                ("MUG-BLK-12", "3PL-EAST", 20, 8),   # available 12, but listed at 40 -> oversell risk
                ("TOTE-NAT", "3PL-EAST", 55, 0),
                ("CAND-LAV", "3PL-EAST", 3, 3),     # all 3 reserved by a cancelled order -> stale reservation
                ("NOTE-A5", "3PL-EAST", 120, 0),
            ],
        )
        conn.executemany(
            "INSERT INTO listings VALUES (?, ?, ?, ?)",
            [
                ("tiktok_shop", "TT-MUG-BLACK", 40, iso(t - timedelta(hours=30))),
                ("tiktok_shop", "TT-TOTE", 55, iso(t - timedelta(hours=2))),
                ("tiktok_shop", "TT-CANDLE-LAV", 0, iso(t - timedelta(hours=5))),
                ("tiktok_shop", "TT-NOTEBOOK-A5-V2", 110, iso(t - timedelta(hours=1))),
                ("web_store", "MUG-BLK-12", 12, iso(t - timedelta(hours=1))),
            ],
        )
        conn.executemany(
            "INSERT INTO sku_mappings VALUES (?, ?, ?)",
            [
                ("tiktok_shop", "TT-MUG-BLACK", "MUG-BLK-12"),
                ("tiktok_shop", "TT-TOTE", "TOTE-NAT"),
                ("tiktok_shop", "TT-CANDLE-LAV", "CAND-LAV"),
                # TT-NOTEBOOK-A5-V2 is intentionally unmapped (listing was re-created with a new SKU)
                ("web_store", "MUG-BLK-12", "MUG-BLK-12"),
            ],
        )
        orders = [
            ("TT-1001", "tiktok_shop", "shipped", None, t - timedelta(days=4), "Austin"),
            ("TT-1002", "tiktok_shop", "paid", None, t - timedelta(hours=52), "Denver"),       # stuck: unmapped SKU
            ("TT-1003", "tiktok_shop", "sent_to_3pl", None, t - timedelta(hours=40), "Tampa"),  # 3PL address exception
            ("TT-1004", "tiktok_shop", "cancelled", None, t - timedelta(hours=70), "Boise"),    # left a reservation behind
            ("TT-1005", "tiktok_shop", "on_hold", "insufficient_stock", t - timedelta(hours=20), "Reno"),
            ("WEB-2001", "web_store", "sent_to_3pl", None, t - timedelta(hours=6), "Omaha"),
        ]
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", [(o[0], o[1], o[2], o[3], iso(o[4]), o[5]) for o in orders])
        conn.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?)",
            [
                ("TT-1001", "TT-TOTE", 1),
                ("TT-1002", "TT-NOTEBOOK-A5-V2", 2),
                ("TT-1003", "TT-MUG-BLACK", 2),
                ("TT-1004", "TT-CANDLE-LAV", 3),
                ("TT-1005", "TT-CANDLE-LAV", 1),
                ("WEB-2001", "MUG-BLK-12", 6),
            ],
        )
        conn.executemany(
            "INSERT INTO reservations VALUES (?, ?, ?, ?)",
            [
                ("TT-1003", "MUG-BLK-12", "3PL-EAST", 2),
                ("WEB-2001", "MUG-BLK-12", "3PL-EAST", 6),
                ("TT-1004", "CAND-LAV", "3PL-EAST", 3),
            ],
        )
        conn.executemany(
            "INSERT INTO shipments VALUES (?, ?, ?, ?, ?)",
            [
                ("TT-1001", "3PL-88120", "delivered", None, iso(t - timedelta(days=1))),
                ("TT-1003", "3PL-88177", "exception", "ADDRESS_INVALID", iso(t - timedelta(hours=26))),
                ("WEB-2001", "3PL-88190", "label_created", None, iso(t - timedelta(hours=5))),
            ],
        )
    conn.close()
    return path


if __name__ == "__main__":
    print(seed())
