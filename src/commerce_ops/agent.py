"""LangGraph agent: investigate with read tools, pause for human approval before any write.

    agent ──(no tool calls)──────────────▶ END
      │
      ├──(read-only tool calls)──▶ tools ──▶ agent
      │
      └──(any write tool call)──▶ approve ──(approved)──▶ tools ──▶ agent
                                     └──(rejected)──▶ agent (told why)
"""

from __future__ import annotations

from typing import Literal, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from .ops import WRITE_TOOLS

SYSTEM_PROMPT = """You are an e-commerce operations assistant for a small shop that sells on
TikTok Shop and its own web store and ships through a 3PL warehouse.

How to work:
- Investigate with the read tools before concluding anything. Base every claim on tool results.
- Explain the root cause in plain language, citing order IDs, SKUs and numbers from the tools.
- When the evidence supports a fix, propose it by CALLING the write tool in the same reply as your
  explanation. Calling a write tool does not run it: the system pauses and shows the call to a human,
  who approves or rejects it. So never ask "shall I go ahead?" in text; make the tool call instead.
  Propose one problem's fix at a time.
- Never guess a SKU mapping: compare the listing with list_products and say why the match is right.
  If more than one product could match, ask the human instead of calling the tool.
- Some problems (for example a 3PL address exception) cannot be fixed with your tools. Say what a
  person needs to do instead.
- If a write is rejected, do not retry it; continue with the rest.
- Finish with a short summary: problems found, fixes applied, and anything left for a human.
"""


def _write_calls(msg: AIMessage) -> list[dict]:
    return [tc for tc in msg.tool_calls if tc["name"] in WRITE_TOOLS]


def build_graph(model: BaseChatModel, tools: Sequence[BaseTool], checkpointer=None):
    bound = model.bind_tools(list(tools))

    async def agent(state: MessagesState):
        reply = await bound.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])
        return {"messages": [reply]}

    def route(state: MessagesState) -> Literal["approve", "tools", "__end__"]:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or not last.tool_calls:
            return END
        return "approve" if _write_calls(last) else "tools"

    def approve(state: MessagesState) -> Command[Literal["tools", "agent"]]:
        last: AIMessage = state["messages"][-1]
        decision = interrupt({
            "proposed_writes": [{"tool": tc["name"], "args": tc["args"]} for tc in _write_calls(last)],
            "explanation": last.content if isinstance(last.content, str) else "",
        })
        if decision.get("approved"):
            return Command(goto="tools")
        note = decision.get("note") or "no reason given"
        rejected = [
            ToolMessage(
                content=f"Not executed: the operator rejected this batch of actions ({note}).",
                tool_call_id=tc["id"],
                name=tc["name"],
            )
            for tc in last.tool_calls
        ]
        return Command(goto="agent", update={"messages": rejected})

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("approve", approve)
    g.add_node("tools", ToolNode(list(tools), handle_tool_errors=True))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route)
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer or InMemorySaver())
