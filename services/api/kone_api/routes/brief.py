"""The agent: prompt -> brief, and follow-up chat edits to the brief."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from kone_api.integrations import anthropic
from kone_api.llm.generate import make_brief
from kone_api.llm.refine import refine_brief

router = APIRouter(prefix="/api")


@router.post("/brief")
async def brief(body: dict):
    prompt = str(body.get("prompt", "")).strip()
    if not prompt:
        raise HTTPException(422, "Describe your warehouse and what you pack.")
    return await make_brief(prompt)


@router.post("/brief/chat")
async def brief_chat(body: dict):
    if not anthropic.configured():
        raise HTTPException(503, "Chat edits need a Claude key; edit the description and read it again instead.")
    if not body.get("brief") or not body.get("messages"):
        raise HTTPException(422, "brief and messages are required")
    try:
        return await refine_brief(body["brief"], body["messages"])
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
