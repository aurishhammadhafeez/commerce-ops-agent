"""Chat model factory. Any OpenAI-compatible endpoint works; presets cover free options.

Set LLM_PROVIDER to one of the presets, or set LLM_BASE_URL / LLM_MODEL yourself.
LLM_API_KEY holds the key (not needed for local Ollama).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel


@dataclass(frozen=True)
class Preset:
    base_url: str
    model: str
    needs_key: bool = True


PRESETS: dict[str, Preset] = {
    # Z.ai (Zhipu) GLM Flash models are listed as free; check z.ai pricing before relying on it.
    "zai": Preset("https://api.z.ai/api/paas/v4", "glm-4.5-flash"),
    # Mainland-China endpoint for the same GLM models.
    "bigmodel": Preset("https://open.bigmodel.cn/api/paas/v4", "glm-4.5-flash"),
    # SiliconFlow serves some small models for free (plain names, no "Pro/" prefix).
    "siliconflow": Preset("https://api.siliconflow.com/v1", "Qwen/Qwen3-8B"),
    # Local model through Ollama's OpenAI-compatible API. Free, runs on your machine.
    "ollama": Preset("http://localhost:11434/v1", "qwen3:8b", needs_key=False),
    # Local model through llama.cpp's llama-server (start it with --jinja so tool calls work).
    # Set LLM_MODEL to the server's --alias if it differs.
    "llamacpp": Preset("http://127.0.0.1:8080/v1", "local-model", needs_key=False),
}


def make_chat_model() -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    provider = os.environ.get("LLM_PROVIDER", "zai").lower()
    preset = PRESETS.get(provider)
    base_url = os.environ.get("LLM_BASE_URL") or (preset.base_url if preset else None)
    model = os.environ.get("LLM_MODEL") or (preset.model if preset else None)
    if not base_url or not model:
        raise SystemExit(
            f"Unknown LLM_PROVIDER '{provider}'. Use one of {', '.join(PRESETS)} "
            "or set LLM_BASE_URL and LLM_MODEL."
        )
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        if preset is not None and not preset.needs_key:
            api_key = "not-needed"
        else:
            raise SystemExit(f"Set LLM_API_KEY for provider '{provider}' (see .env.example).")
    return ChatOpenAI(base_url=base_url, model=model, api_key=api_key, temperature=0, timeout=120)
