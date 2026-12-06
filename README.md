# commerce-ops-agent

An AI agent that investigates e-commerce operations problems (stuck orders, oversell risk,
stale stock reservations, 3PL exceptions) and proposes fixes, with a human approving every change.

- **Agent:** [LangGraph](https://github.com/langchain-ai/langgraph) graph with a tool-calling loop,
  a human-in-the-loop `interrupt` before any write, and checkpointed state.
- **Tools:** served by an [MCP](https://modelcontextprotocol.io) server over stdio, so any MCP
  client (Claude Desktop, IDEs, other agents) can use the same tools. The server also has a
  `--read-only` mode.
- **Model:** any OpenAI-compatible endpoint. Presets for free options: a local model through
  llama.cpp or Ollama, Z.ai GLM Flash, or SiliconFlow's free Qwen models. Tested locally with
  Qwen4-35B-A3B on a 32 GB M1 Max.
- **Data:** a SQLite database of made-up sample data for a small shop that sells on TikTok Shop
  and its own web store and ships through a 3PL. The seed contains four planted problems.
- **Quality:** unit tests for every operation, graph tests that run the real MCP server with a
  scripted model (no LLM needed), and an eval harness that scores a real model on the planted
  problems.

This is a demo project with fictional data. It is modelled on the kind of marketplace and
fulfillment workflows I have built, but contains no client code or data.

## How it works

```
question ─▶ agent (LLM + tools) ──no tool calls──▶ answer
               ▲      │
               │      ├─ read tools only ─▶ tools (MCP) ─┐
               │      │                                   │
               │      └─ any write tool ─▶ approve ──yes─▶┤
               │                           (interrupt)    │
               │                              └──no──▶ "rejected" result
               └──────────────────────────────────────────┘
```

| Read tools | Write tools (need approval) |
|---|---|
| `get_order`, `search_orders`, `get_inventory`, `list_listings`, `find_stock_mismatches`, `list_products`, `get_audit_log` | `sync_listing_quantity`, `create_sku_mapping`, `release_reservation`, `set_order_hold` |

Write tools validate their inputs (for example, only a cancelled order's reservation can be
released) and record every change in an audit log.

## Planted problems in the sample data

| Problem | Evidence | Expected fix |
|---|---|---|
| Order `TT-1002` never reached the 3PL | its item `TT-NOTEBOOK-A5-V2` has no SKU mapping (listing was re-created) | map it to `NOTE-A5` |
| Oversell risk on TikTok Shop | `TT-MUG-BLACK` lists 40, only 12 available | sync the listing to 12 |
| `TT-1005` on hold for insufficient stock | cancelled order `TT-1004` still reserves all 3 candles | release `TT-1004`'s reservation |
| `TT-1003` stuck at the 3PL | shipment exception `ADDRESS_INVALID` | none with tools; a person must confirm the address |

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # then pick a provider and add your key
```

Free model options (check each provider's current terms; free tiers change):

| `LLM_PROVIDER` | Model | Key |
|---|---|---|
| `zai` | `glm-4.5-flash` (Z.ai) | free account at z.ai |
| `bigmodel` | `glm-4.5-flash` (Zhipu mainland endpoint) | free account at open.bigmodel.cn |
| `siliconflow` | `Qwen/Qwen3-8B` | free account at siliconflow.com |
| `llamacpp` | any GGUF served by `llama-server --jinja` (set `LLM_MODEL` to its alias) | none |
| `ollama` | `qwen3:8b`, runs locally | none (`ollama pull qwen3:8b`) |

Any other OpenAI-compatible endpoint works with `LLM_BASE_URL` and `LLM_MODEL`.

## Use

```bash
commerce-ops "Order TT-1002 was paid two days ago but never shipped. Why?"
commerce-ops "Check our listings for overselling risk and fix what you can."
commerce-ops --reset-data      # restore the sample data
```

The agent prints each tool call and result, then stops and asks before any write.

To use the tools from another MCP client, point it at `commerce-ops-mcp` (or
`python -m commerce_ops.mcp_server --read-only`).

## Tests and evals

```bash
pytest                         # no LLM or network needed
python evals/run_evals.py      # scores the configured model on the 4 planted problems
python evals/run_evals.py --runs 3
```

The eval rejects every proposed write so the data never changes, and checks that the agent
(1) proposed the right fix, (2) proposed no wrong fix, and (3) named the key evidence in its answer.
Results are saved to `evals/results/`.

### Results

Local run on 7 Dec 2026: Qwen4-35B-A3B (unsloth GGUF, UD-Q3_K_XL) served by llama.cpp on a
32 GB M1 Max, `--runs 3`.

| Case | Passed | Typical time | Tool calls |
|---|---|---|---|
| Stuck order, unmapped SKU | 3/3 | ~21 s | 4 |
| Oversell risk across listings | 3/3 | 30-44 s | 9-11 |
| Stale reservation blocking an order | 3/3 | ~14 s | 4 |
| 3PL address exception (no tool fix) | 3/3 | ~8 s | 1 |

The first run scored 1/4: the model diagnosed every problem correctly but asked "shall I go
ahead?" in text instead of calling the write tool. The system prompt now says that calling a write
tool only proposes it, because the graph pauses for approval, and the score went to 12/12.
The eval was also changed to accept any correct fix the agent finds on the way, rather than
penalising it for fixing a second real problem.

## Project layout

```
src/commerce_ops/
  db.py          SQLite schema and sample-data seed
  ops.py         read and write operations (plain functions, unit-tested)
  mcp_server.py  MCP server exposing ops as tools
  tools.py       loads the MCP tools into LangChain
  agent.py       LangGraph graph with the approval step
  llm.py         OpenAI-compatible model factory and free presets
  cli.py         interactive command line
tests/           unit, MCP and graph tests
evals/           eval cases and runner
```

## License

MIT
