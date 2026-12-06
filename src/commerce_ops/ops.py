"""Operations over the shop database. Plain functions, so they can be tested without MCP.

Read functions never change data. Write functions record every change in audit_log.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from .db import iso, now


def _rows(cur: sqlite3.Cursor) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _available(conn: sqlite3.Connection, sku: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(on_hand - reserved), 0) AS a FROM inventory WHERE sku = ?", (sku,)
    ).fetchone()
    return int(row["a"])


def _audit(conn: sqlite3.Connection, action: str, detail: dict) -> None:
    conn.execute(
        "INSERT INTO audit_log (at, action, detail) VALUES (?, ?, ?)",
        (iso(now()), action, json.dumps(detail, sort_keys=True)),
    )


# ---------------------------------------------------------------- read

def get_order(conn: sqlite3.Connection, order_id: str) -> dict:
    order = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if order is None:
        return {"error": f"order {order_id} not found"}
    items = _rows(conn.execute(
        """SELECT i.channel_sku, i.quantity, m.sku AS mapped_sku
           FROM order_items i
           LEFT JOIN sku_mappings m ON m.channel = ? AND m.channel_sku = i.channel_sku
           WHERE i.order_id = ?""",
        (order["channel"], order_id),
    ))
    shipment = conn.execute("SELECT * FROM shipments WHERE order_id = ?", (order_id,)).fetchone()
    reservations = _rows(conn.execute("SELECT sku, warehouse, quantity FROM reservations WHERE order_id = ?", (order_id,)))
    return {
        **dict(order),
        "items": items,
        "reservations": reservations,
        "shipment": dict(shipment) if shipment else None,
    }


def search_orders(conn: sqlite3.Connection, status: str | None = None, older_than_hours: int | None = None) -> list[dict]:
    sql, args = "SELECT order_id, channel, status, hold_reason, created_at FROM orders WHERE 1=1", []
    if status:
        sql += " AND status = ?"
        args.append(status)
    if older_than_hours is not None:
        sql += " AND created_at <= ?"
        args.append(iso(now() - timedelta(hours=older_than_hours)))
    return _rows(conn.execute(sql + " ORDER BY created_at", args))


def get_inventory(conn: sqlite3.Connection, sku: str) -> dict:
    rows = _rows(conn.execute("SELECT warehouse, on_hand, reserved FROM inventory WHERE sku = ?", (sku,)))
    if not rows:
        return {"error": f"sku {sku} not found"}
    reservations = _rows(conn.execute(
        """SELECT r.order_id, r.quantity, o.status AS order_status
           FROM reservations r JOIN orders o USING (order_id) WHERE r.sku = ?""",
        (sku,),
    ))
    return {"sku": sku, "warehouses": rows, "available": _available(conn, sku), "reservations": reservations}


def list_listings(conn: sqlite3.Connection, channel: str | None = None) -> list[dict]:
    sql = """SELECT l.channel, l.channel_sku, l.listed_quantity, l.updated_at, m.sku AS mapped_sku
             FROM listings l LEFT JOIN sku_mappings m USING (channel, channel_sku)"""
    args: list = []
    if channel:
        sql += " WHERE l.channel = ?"
        args.append(channel)
    return _rows(conn.execute(sql + " ORDER BY l.channel, l.channel_sku", args))


def find_stock_mismatches(conn: sqlite3.Connection) -> list[dict]:
    """Listings whose quantity differs from available stock, plus unmapped listings."""
    out = []
    for l in list_listings(conn):
        if l["mapped_sku"] is None:
            out.append({**l, "problem": "unmapped_listing"})
            continue
        available = _available(conn, l["mapped_sku"])
        if l["listed_quantity"] != available:
            out.append({
                **l,
                "available": available,
                "problem": "oversell_risk" if l["listed_quantity"] > available else "under_listed",
            })
    return out


def list_products(conn: sqlite3.Connection) -> list[dict]:
    return _rows(conn.execute("SELECT sku, name FROM products ORDER BY sku"))


def get_audit_log(conn: sqlite3.Connection) -> list[dict]:
    return _rows(conn.execute("SELECT at, action, detail FROM audit_log ORDER BY id"))


# ---------------------------------------------------------------- write

def sync_listing_quantity(conn: sqlite3.Connection, channel: str, channel_sku: str) -> dict:
    """Set a listing's quantity to the mapped SKU's available stock."""
    row = conn.execute(
        """SELECT l.listed_quantity, m.sku FROM listings l
           LEFT JOIN sku_mappings m USING (channel, channel_sku)
           WHERE l.channel = ? AND l.channel_sku = ?""",
        (channel, channel_sku),
    ).fetchone()
    if row is None:
        return {"error": f"listing {channel}/{channel_sku} not found"}
    if row["sku"] is None:
        return {"error": f"listing {channel}/{channel_sku} is not mapped to a SKU; map it first"}
    new_qty = _available(conn, row["sku"])
    with conn:
        conn.execute(
            "UPDATE listings SET listed_quantity = ?, updated_at = ? WHERE channel = ? AND channel_sku = ?",
            (new_qty, iso(now()), channel, channel_sku),
        )
        _audit(conn, "sync_listing_quantity", {"channel": channel, "channel_sku": channel_sku, "from": row["listed_quantity"], "to": new_qty})
    return {"ok": True, "channel": channel, "channel_sku": channel_sku, "from": row["listed_quantity"], "to": new_qty}


def create_sku_mapping(conn: sqlite3.Connection, channel: str, channel_sku: str, sku: str) -> dict:
    if conn.execute("SELECT 1 FROM products WHERE sku = ?", (sku,)).fetchone() is None:
        return {"error": f"sku {sku} does not exist"}
    if conn.execute("SELECT 1 FROM sku_mappings WHERE channel = ? AND channel_sku = ?", (channel, channel_sku)).fetchone():
        return {"error": f"{channel}/{channel_sku} is already mapped"}
    with conn:
        conn.execute("INSERT INTO sku_mappings VALUES (?, ?, ?)", (channel, channel_sku, sku))
        _audit(conn, "create_sku_mapping", {"channel": channel, "channel_sku": channel_sku, "sku": sku})
    return {"ok": True, "channel": channel, "channel_sku": channel_sku, "sku": sku}


def release_reservation(conn: sqlite3.Connection, order_id: str) -> dict:
    """Release stock reserved by a cancelled order."""
    order = conn.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if order is None:
        return {"error": f"order {order_id} not found"}
    if order["status"] != "cancelled":
        return {"error": f"order {order_id} is {order['status']}; only cancelled orders can have reservations released"}
    rows = _rows(conn.execute("SELECT sku, warehouse, quantity FROM reservations WHERE order_id = ?", (order_id,)))
    if not rows:
        return {"error": f"order {order_id} has no reservations"}
    with conn:
        for r in rows:
            conn.execute(
                "UPDATE inventory SET reserved = reserved - ? WHERE sku = ? AND warehouse = ?",
                (r["quantity"], r["sku"], r["warehouse"]),
            )
        conn.execute("DELETE FROM reservations WHERE order_id = ?", (order_id,))
        _audit(conn, "release_reservation", {"order_id": order_id, "released": rows})
    return {"ok": True, "order_id": order_id, "released": rows}


def set_order_hold(conn: sqlite3.Connection, order_id: str, hold: bool, reason: str = "") -> dict:
    """Put an order on hold (with a reason) or release it back to 'paid'."""
    order = conn.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if order is None:
        return {"error": f"order {order_id} not found"}
    if hold:
        if not reason:
            return {"error": "a reason is required to hold an order"}
        new_status, new_reason = "on_hold", reason
    else:
        if order["status"] != "on_hold":
            return {"error": f"order {order_id} is not on hold"}
        new_status, new_reason = "paid", None
    with conn:
        conn.execute("UPDATE orders SET status = ?, hold_reason = ? WHERE order_id = ?", (new_status, new_reason, order_id))
        _audit(conn, "set_order_hold", {"order_id": order_id, "from": order["status"], "to": new_status, "reason": reason})
    return {"ok": True, "order_id": order_id, "status": new_status}


READ_TOOLS = ("get_order", "search_orders", "get_inventory", "list_listings", "find_stock_mismatches", "list_products", "get_audit_log")
WRITE_TOOLS = ("sync_listing_quantity", "create_sku_mapping", "release_reservation", "set_order_hold")
