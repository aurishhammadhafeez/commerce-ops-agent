"""Run the agent against evals/cases.json with a real model and score each case.

Every proposed write is rejected automatically, so the sample data never changes and each case
is judged on (1) whether the agent proposed the right fix, (2) whether it avoided wrong fixes,
and (3) whether its answer names the key evidence.

    python evals/run_evals.py            # uses LLM_PROVIDER / LLM_API_KEY from .env
    python evals/run_evals.py --runs 3   # repeat each case to see how stable the agent is
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from commerce_ops.agent import build_graph
from commerce_ops.db import seed
from commerce_ops.llm import make_chat_model
from commerce_ops.tools import load_tools

HERE = Path(__file__).parent
THINK = re.compile(r"<think>.*?</think>", re.S)


def _matches(expected: dict, proposed: dict) -> bool:
    return proposed["tool"] == expected["tool"] and all(
        str(proposed["args"].get(k, "")).lower() == str(v).lower() for k, v in expected["args"].items()
    )


async def run_case(case: dict, model, tools) -> dict:
    graph = build_graph(model, tools)
    config = {"configurable": {"thread_id": case["id"]}, "recursion_limit": 30}
    payload = {"messages": [HumanMessage(case["question"])]}
    proposed, tool_calls, error = [], [], None
    start = time.monotonic()
    try:
        while True:
            result = await graph.ainvoke(payload, config)
            state = await graph.aget_state(config)
            if not state.interrupts:
                break
            proposed += state.interrupts[0].value["proposed_writes"]
            payload = Command(resume={"approved": False, "note": "evaluation run: writes are never applied"})
        msgs = result["messages"]
        tool_calls = [tc["name"] for m in msgs if isinstance(m, AIMessage) for tc in m.tool_calls]
        final = THINK.sub("", str(msgs[-1].content)).strip()
    except Exception as e:  # a crash is a failed case, not a crashed eval
        final, error = "", f"{type(e).__name__}: {e}"

    expected = case["expect_write"]
    checks = {
        "right_fix_proposed": expected is None or any(_matches(expected, p) for p in proposed),
        "no_wrong_fix": not any(p["tool"] in case["forbid_writes"] for p in proposed),
        "answer_cites_evidence": all(k.lower() in final.lower() for k in case["expect_answer_mentions"]),
        "no_error": error is None,
    }
    return {
        "id": case["id"],
        "passed": all(checks.values()),
        "checks": checks,
        "proposed_writes": proposed,
        "tool_calls": tool_calls,
        "seconds": round(time.monotonic() - start, 1),
        "final_answer": final,
        "error": error,
    }


async def main(runs: int) -> None:
    load_dotenv()
    cases = json.loads((HERE / "cases.json").read_text())
    model = make_chat_model()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for case in cases:
            for i in range(runs):
                db = seed(Path(tmp) / f"{case['id']}-{i}.db")  # fresh data for every run
                r = await run_case(case, model, await load_tools(db_path=db))
                results.append(r)
                mark = "PASS" if r["passed"] else "FAIL"
                failed = [k for k, v in r["checks"].items() if not v]
                print(f"{mark}  {case['id']}  ({r['seconds']}s, {len(r['tool_calls'])} tool calls){'  failed: ' + ', '.join(failed) if failed else ''}")
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed")
    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"model": getattr(model, "model_name", "?"), "results": results}, indent=2))
    print(f"details: {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    asyncio.run(main(ap.parse_args().runs))
