"""Tests that start the real MCP server over stdio and drive the LangGraph agent with a scripted model."""

import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from commerce_ops import ops
from commerce_ops.agent import build_graph
from commerce_ops.db import connect
from commerce_ops.tools import load_tools

from .conftest import ScriptedModel, tool_call


async def test_mcp_server_exposes_tools(db_path):
    names = {t.name for t in await load_tools(db_path=db_path)}
    assert set(ops.READ_TOOLS) | set(ops.WRITE_TOOLS) == names


async def test_mcp_read_only_mode_hides_writes(db_path):
    names = {t.name for t in await load_tools(read_only=True, db_path=db_path)}
    assert names == set(ops.READ_TOOLS)


async def test_mcp_tool_call_reads_db(db_path):
    tools = {t.name: t for t in await load_tools(db_path=db_path)}
    result = await tools["get_inventory"].ainvoke({"sku": "MUG-BLK-12"})
    text = result if isinstance(result, str) else json.dumps(result)
    assert "MUG-BLK-12" in text and "12" in text


def _script():
    return ScriptedModel(replies=[
        AIMessage("", tool_calls=[tool_call("find_stock_mismatches", {}, "c1")]),
        AIMessage(
            "TT-MUG-BLACK lists 40 but only 12 are available. Proposing a sync.",
            tool_calls=[tool_call("sync_listing_quantity", {"channel": "tiktok_shop", "channel_sku": "TT-MUG-BLACK"}, "c2")],
        ),
        AIMessage("Done."),
    ])


async def _run_until_interrupt(graph, config):
    await graph.ainvoke({"messages": [HumanMessage("check listings")]}, config)
    return await graph.aget_state(config)


async def test_write_waits_for_approval_then_applies(db_path):
    graph = build_graph(_script(), await load_tools(db_path=db_path))
    config = {"configurable": {"thread_id": "t1"}}
    state = await _run_until_interrupt(graph, config)

    assert state.next == ("approve",)
    assert state.interrupts[0].value["proposed_writes"] == [
        {"tool": "sync_listing_quantity", "args": {"channel": "tiktok_shop", "channel_sku": "TT-MUG-BLACK"}}
    ]
    with connect(db_path) as c:  # nothing written before approval
        assert ops.get_audit_log(c) == []

    final = await graph.ainvoke(Command(resume={"approved": True}), config)
    assert final["messages"][-1].content == "Done."
    with connect(db_path) as c:
        assert [e["action"] for e in ops.get_audit_log(c)] == ["sync_listing_quantity"]
        assert [l["listed_quantity"] for l in ops.list_listings(c, "tiktok_shop") if l["channel_sku"] == "TT-MUG-BLACK"] == [12]


async def test_rejected_write_is_not_executed(db_path):
    graph = build_graph(_script(), await load_tools(db_path=db_path))
    config = {"configurable": {"thread_id": "t2"}}
    await _run_until_interrupt(graph, config)

    final = await graph.ainvoke(Command(resume={"approved": False, "note": "check with the warehouse first"}), config)
    rejection = [m for m in final["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == "c2"]
    assert len(rejection) == 1 and "rejected" in rejection[0].content and "warehouse" in rejection[0].content
    with connect(db_path) as c:
        assert ops.get_audit_log(c) == []


async def test_read_only_calls_need_no_approval(db_path):
    model = ScriptedModel(replies=[
        AIMessage("", tool_calls=[tool_call("get_order", {"order_id": "TT-1003"}, "c1")]),
        AIMessage("The 3PL flagged ADDRESS_INVALID; a person needs to confirm the address with the buyer."),
    ])
    graph = build_graph(model, await load_tools(db_path=db_path))
    final = await graph.ainvoke({"messages": [HumanMessage("what's wrong with TT-1003?")]}, {"configurable": {"thread_id": "t3"}})
    assert "ADDRESS_INVALID" in final["messages"][-1].content
    tool_msgs = [m for m in final["messages"] if isinstance(m, ToolMessage)]
    assert "ADDRESS_INVALID" in str(tool_msgs[0].content)
