# Prompt: Architecture Review

Use this prompt when reviewing architectural decisions or planning major changes in Aurora.

---

Review the architecture of the following change/decision in Aurora.

**Scope:** {WHAT_TO_REVIEW}

**Context:**
- FastAPI async backend (router → service → DB layers)
- 16 themed AI agents via `agent_runtime.py`
- Chief Agent orchestrates via `asyncio.gather()`
- LLM Gateway: all LLM via `backend/app/services/llm.py`
- Optional modules (browser, Obsidian) off by default via env flags
- Existing ADRs: `docs/adr/0001` through `docs/adr/0006`

**Review questions:**
1. Layer separation maintained? (no business logic in routers, no DB in routers)
2. Does this create circular imports?
3. Does this affect optional module boundaries (Playwright, Obsidian)?
4. Is there an existing ADR covering this decision?
5. If a new technology is introduced — is there an ADR?
6. Does this affect the LLM Gateway single-entry-point pattern?
7. Does this affect agent orchestration in `chief_agent.py`?
8. Performance: does this block the async event loop?

**If recommending a new approach:**
- Compare to current approach
- State trade-offs explicitly
- Reference existing ADR if relevant
- Draft ADR title if a new one is needed

**Output:**
- Verdict: ALIGNED | CONCERN | MAJOR_ISSUE
- Issues found (if any)
- ADR recommendation (if needed)
- Alternative approach (if applicable)
