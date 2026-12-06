from __future__ import annotations

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from commerce_ops.db import connect, seed


@pytest.fixture
def db_path(tmp_path):
    return seed(tmp_path / "shop.db")


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


class ScriptedModel(BaseChatModel):
    """A fake chat model that returns pre-written replies in order, so graph tests need no LLM."""

    replies: list[AIMessage]

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


def tool_call(name: str, args: dict, call_id: str) -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}
