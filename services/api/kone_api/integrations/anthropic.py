"""Claude through the Messages API. Structured output only: the model must answer by calling one tool, so it
cannot invent fields."""

from __future__ import annotations

import httpx

from kone_api import config


def configured() -> bool:
    return bool(config.ANTHROPIC_KEY)


async def tool_call(system: str, messages: list[dict], tool: dict, max_tokens: int = 2000, model: str | None = None,
                    timeout: float = 60) -> dict:
    """Send a conversation and return the input of the forced tool call."""
    headers = {"x-api-key": config.ANTHROPIC_KEY, "anthropic-version": "2023-06-01"}
    if config.ANTHROPIC_WORKSPACE:
        headers["anthropic-workspace-id"] = config.ANTHROPIC_WORKSPACE
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post("https://api.anthropic.com/v1/messages", headers=headers,
                         json={"model": model or config.LLM_MODEL, "max_tokens": max_tokens, "system": system, "tools": [tool],
                               "tool_choice": {"type": "tool", "name": tool["name"]}, "messages": messages})
    if r.status_code >= 400:
        raise RuntimeError(f"Claude {r.status_code}: {r.text[:300]}")
    return next(b["input"] for b in r.json()["content"] if b["type"] == "tool_use")
