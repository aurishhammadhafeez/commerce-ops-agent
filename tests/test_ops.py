import json

from commerce_ops import ops


def test_mismatches_find_seeded_problems(conn):
    found = {(m["channel_sku"], m["problem"]) for m in ops.find_stock_mismatches(conn)}
    assert found == {("TT-MUG-BLACK", "oversell_risk"), ("TT-NOTEBOOK-A5-V2", "unmapped_listing")}


def test_stuck_order_has_unmapped_item(conn):
    order = ops.get_order(conn, "TT-1002")
    assert order["status"] == "paid"
    assert order["items"] == [{"channel_sku": "TT-NOTEBOOK-A5-V2", "quantity": 2, "mapped_sku": None}]


def test_sync_listing_sets_available_and_audits(conn):
    result = ops.sync_listing_quantity(conn, "tiktok_shop", "TT-MUG-BLACK")
    assert result == {"ok": True, "channel": "tiktok_shop", "channel_sku": "TT-MUG-BLACK", "from": 40, "to": 12}
    assert "TT-MUG-BLACK" not in {m["channel_sku"] for m in ops.find_stock_mismatches(conn)}
    log = ops.get_audit_log(conn)
    assert [e["action"] for e in log] == ["sync_listing_quantity"]
    assert json.loads(log[0]["detail"])["to"] == 12


def test_sync_refuses_unmapped_listing(conn):
    assert "not mapped" in ops.sync_listing_quantity(conn, "tiktok_shop", "TT-NOTEBOOK-A5-V2")["error"]


def test_mapping_then_order_resolves(conn):
    assert ops.create_sku_mapping(conn, "tiktok_shop", "TT-NOTEBOOK-A5-V2", "NOTE-A5")["ok"]
    assert ops.get_order(conn, "TT-1002")["items"][0]["mapped_sku"] == "NOTE-A5"
    assert "already mapped" in ops.create_sku_mapping(conn, "tiktok_shop", "TT-NOTEBOOK-A5-V2", "NOTE-A5")["error"]
    assert "does not exist" in ops.create_sku_mapping(conn, "web_store", "X", "NOPE")["error"]


def test_release_reservation_only_for_cancelled_orders(conn):
    assert ops.get_inventory(conn, "CAND-LAV")["available"] == 0
    assert "only cancelled" in ops.release_reservation(conn, "TT-1003")["error"]
    assert ops.release_reservation(conn, "TT-1004")["ok"]
    assert ops.get_inventory(conn, "CAND-LAV")["available"] == 3
    assert "no reservations" in ops.release_reservation(conn, "TT-1004")["error"]


def test_order_hold_rules(conn):
    assert "reason is required" in ops.set_order_hold(conn, "TT-1003", True)["error"]
    assert ops.set_order_hold(conn, "TT-1005", False)["status"] == "paid"
    assert "not on hold" in ops.set_order_hold(conn, "TT-1005", False)["error"]


def test_search_orders_filters(conn):
    assert [o["order_id"] for o in ops.search_orders(conn, status="paid", older_than_hours=48)] == ["TT-1002"]
    assert [o["order_id"] for o in ops.search_orders(conn, status="paid", older_than_hours=60)] == []
