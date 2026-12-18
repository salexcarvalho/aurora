# Skill: Architecture Review

Review architectural decisions and system structure in Aurora.

## Trigger

When asked to review a proposed architectural change or design decision.

## Steps

1. Read `.ai/architecture.md` for current architecture
2. Read existing ADRs in `docs/adr/` relevant to the topic
3. Check proposed change against layer rules
4. Check for circular import risk
5. Check optional module boundaries
6. Check LLM gateway single-entry-point
7. Assess blast radius: which files/services affected
8. Produce verdict and recommendation

## Layer Rules

```
Router → Service → DB (models)
         ↓
         LLM (via llm.py only)
```

Violations:
- Business logic in router — FAIL
- DB calls in router — FAIL  
- LLM calls not via `llm.py` — FAIL
- Circular imports — FAIL

## Output Format

```
Verdict: ALIGNED | CONCERN | MAJOR_ISSUE

Findings:
- [CRITICAL/HIGH/MEDIUM] — [specific issue]

Recommendation:
- [What to do instead]

ADR needed: YES / NO
ADR title (if yes): "ADR-NNNN: [Title]"
```
