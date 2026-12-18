# Skill: Performance Review

## Purpose
Identify performance bottlenecks in the Aurora system — slow queries, N+1, LLM cost, memory leaks.

## When to Use
- When briefing is slow
- When DB queries are identified as slow
- When LLM costs are unexpectedly high

## Inputs
- Area to analyze (DB / LLM / frontend / startup)
- Performance symptoms

## Steps
1. Identify the slow code path
2. For DB: check for N+1 queries — look for queries inside loops
3. For DB: check for missing indexes on FK columns or WHERE columns
4. For LLM: check if cache is enabled and cache hit rate
5. For LLM: check if 16 agents run truly in parallel (`asyncio.gather`)
6. For frontend: check React Query cache settings, unnecessary re-renders
7. For startup: check DB seed running on every start (should be idempotent)
8. Measure before and after if possible

## Validation
- [ ] Identified bottleneck quantified (not just guessed)
- [ ] Fix doesn't change correctness (only speed)
- [ ] Tests still pass after fix
- [ ] LLM cache not disabled

## Output Format
```
## Performance Review

### Bottleneck Found
File: ...
Issue: ...
Impact: ...

### Fix Applied
...

### Improvement
Before: ~Xms  After: ~Yms  (or estimated)
```
