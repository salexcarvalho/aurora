from __future__ import annotations

from fastapi import APIRouter

from app.schemas import PromptRequest, PromptResponse
from app.services.prompt_builder import build_prompt

router = APIRouter(prefix="/prompts", tags=["prompts"])


@router.post("/codex", response_model=PromptResponse)
async def codex_prompt(body: PromptRequest):
    return PromptResponse(prompt=build_prompt("codex", body))


@router.post("/claude-code", response_model=PromptResponse)
async def claude_code_prompt(body: PromptRequest):
    return PromptResponse(prompt=build_prompt("claude-code", body))
