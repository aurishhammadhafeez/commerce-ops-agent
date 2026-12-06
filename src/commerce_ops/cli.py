"""Interactive command line: ask a question, watch the agent's tool calls, approve or reject writes.

    commerce-ops "Why hasn't order TT-1002 shipped?"
    commerce-ops --auto-reject "Check all listings for stock problems"
    commerce-ops --reset-data            (re-seed the sample database)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import uuid

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from .agent import build_graph
from .db import DEFAULT_DB, seed
from .llm import make_chat_model
from .tools import load_tools

THINK = re.compile(r"<think>.*?</think>", re.S)


def _text(content) -> str:
    if isinstance(content, list):
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return THINK.sub("", content or "").strip()


def _show(msg) -> None:
    if isinstance(msg, AIMessage):
        if _text(msg.content):
            print(f"\nagent> {_text(msg.content)}")
        for tc in msg.tool_calls:
            print(f"  -> {tc['name']}({json.dumps(tc['args'])})")
    elif isinstance(msg, ToolMessage):
        body = _text(msg.content)
        print(f"  <- {msg.name}: {body[:300]}{'…' if len(body) > 300 else ''}")


async def run(question: str, auto: str | None) -> None:
    graph = build_graph(make_chat_model(), await load_tools())
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 40}
    payload = {"messages": [HumanMessage(question)]}
    while True:
        async for update in graph.astream(payload, config, stream_mode="updates"):
            for node, data in update.items():
                if node == "__interrupt__":
                    continue
                for m in (data or {}).get("messages", []):
                    _show(m)
        state = await graph.aget_state(config)
        if not state.interrupts:
            break
        request = state.interrupts[0].value
        print("\n=== approval needed ===")
        for w in request["proposed_writes"]:
            print(f"  {w['tool']}({json.dumps(w['args'])})")
        if auto:
            answer = "y" if auto == "approve" else "n"
            print(f"(auto-{auto})")
        else:
            answer = input("Approve? [y/N] ").strip().lower()
        note = "" if answer == "y" or auto else input("Reason (optional): ").strip()
        payload = Command(resume={"approved": answer == "y", "note": note or ("auto-rejected" if auto else "")})


def main() -> None:
    load_dotenv()
    p = argparse.ArgumentParser(prog="commerce-ops", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question", nargs="?", help="what to ask the agent")
    p.add_argument("--reset-data", action="store_true", help="re-create the sample database")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--auto-approve", action="store_const", const="approve", dest="auto")
    g.add_argument("--auto-reject", action="store_const", const="reject", dest="auto")
    a = p.parse_args()
    if a.reset_data or not DEFAULT_DB.exists():
        print(f"seeded {seed()}")
    if a.question:
        asyncio.run(run(a.question, a.auto))
    elif not a.reset_data:
        p.print_help()


if __name__ == "__main__":
    main()
