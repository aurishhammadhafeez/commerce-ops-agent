"""MCP server exposing the shop's operations as tools (stdio transport).

Run:  python -m commerce_ops.mcp_server            (read and write tools)
      python -m commerce_ops.mcp_server --read-only (read tools only)

Any MCP client can use it, not only this project's agent.
"""

from __future__ import annotations

import sys

from mcp.server.fastmcp import FastMCP

from . import ops
from .db import DEFAULT_DB, connect

mcp = FastMCP("commerce-ops", log_level="WARNING")


def _conn():
    # A fresh connection per call keeps the server simple and safe across threads.
    return connect(DEFAULT_DB)


# ---------------------------------------------------------------- read tools

@mcp.tool()
def get_order(order_id: str) -> dict:
    """Get one order with its items (and the internal SKU each item maps to, or null if unmapped),
    stock reservations and 3PL shipment status."""
    with _conn() as c:
        return ops.get_order(c, order_id)


@mcp.tool()
def search_orders(status: str | None = None, older_than_hours: int | None = None) -> list[dict]:
    """List orders, optionally filtered by status (paid, sent_to_3pl, shipped, on_hold, cancelled)
    and by minimum age in hours."""
    with _conn() as c:
        return ops.search_orders(c, status, older_than_hours)


@mcp.tool()
def get_inventory(sku: str) -> dict:
    """Get on-hand, reserved and available stock for an internal SKU, and which orders hold reservations."""
    with _conn() as c:
        return ops.get_inventory(c, sku)


@mcp.tool()
def list_listings(channel: str | None = None) -> list[dict]:
    """List marketplace listings (tiktok_shop, web_store) with listed quantity and mapped internal SKU."""
    with _conn() as c:
        return ops.list_listings(c, channel)


@mcp.tool()
def find_stock_mismatches() -> list[dict]:
    """Find listings whose listed quantity differs from available stock, and listings with no SKU mapping."""
    with _conn() as c:
        return ops.find_stock_mismatches(c)


@mcp.tool()
def list_products() -> list[dict]:
    """List internal products (SKU and name)."""
    with _conn() as c:
        return ops.list_products(c)


@mcp.tool()
def get_audit_log() -> list[dict]:
    """List every change made through the write tools."""
    with _conn() as c:
        return ops.get_audit_log(c)


# ---------------------------------------------------------------- write tools

def _register_write_tools() -> None:
    @mcp.tool()
    def sync_listing_quantity(channel: str, channel_sku: str) -> dict:
        """WRITE. Set a listing's quantity to the available stock of its mapped SKU."""
        with _conn() as c:
            return ops.sync_listing_quantity(c, channel, channel_sku)

    @mcp.tool()
    def create_sku_mapping(channel: str, channel_sku: str, sku: str) -> dict:
        """WRITE. Map a marketplace listing SKU to an internal SKU."""
        with _conn() as c:
            return ops.create_sku_mapping(c, channel, channel_sku, sku)

    @mcp.tool()
    def release_reservation(order_id: str) -> dict:
        """WRITE. Release stock still reserved by a cancelled order."""
        with _conn() as c:
            return ops.release_reservation(c, order_id)

    @mcp.tool()
    def set_order_hold(order_id: str, hold: bool, reason: str = "") -> dict:
        """WRITE. Put an order on hold (reason required) or release a held order back to 'paid'."""
        with _conn() as c:
            return ops.set_order_hold(c, order_id, hold, reason)


def main() -> None:
    if "--read-only" not in sys.argv:
        _register_write_tools()
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
