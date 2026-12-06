"""Load the shop's tools from the MCP server over stdio, as LangChain tools."""

from __future__ import annotations

import os
import sys

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from .db import DEFAULT_DB


def mcp_client(read_only: bool = False, db_path: str | os.PathLike | None = None) -> MultiServerMCPClient:
    args = ["-m", "commerce_ops.mcp_server"] + (["--read-only"] if read_only else [])
    env = {**os.environ, "COMMERCE_OPS_DB": str(db_path or DEFAULT_DB)}
    return MultiServerMCPClient({
        "commerce-ops": {"command": sys.executable, "args": args, "transport": "stdio", "env": env},
    })


async def load_tools(read_only: bool = False, db_path: str | os.PathLike | None = None) -> list[BaseTool]:
    return await mcp_client(read_only, db_path).get_tools()
