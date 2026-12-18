"""Schemas dos runs de execução via Orca (V3)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

RunState = Literal["dispatched", "running", "asking", "done", "error"]


class RunSnapshot(BaseModel):
    tail: list[str] = []
    ahead: int | None = None
    dirty_count: int | None = None
    checked_at: str | None = None
    agent_state: str | None = None
    # Presente só em runs que falharam no despacho (motivo curto, sem conteúdo de terminal).
    error: str | None = None


class RunOut(BaseModel):
    id: str
    plan_id: str
    project_id: str | None
    project_name: str | None
    worktree_path: str
    branch: str
    state: RunState
    last_snapshot: RunSnapshot | None
    pr_url: str | None
    created_at: datetime
    finished_at: datetime | None


class RunListOut(BaseModel):
    items: list[RunOut]
