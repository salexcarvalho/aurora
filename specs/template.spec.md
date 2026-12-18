# [Feature Name] Spec

**Status:** Draft | In Progress | Implemented | Cancelled  
**Created:** YYYY-MM-DD  
**Agent roles:** backend-agent, frontend-agent, qa-agent (list relevant)  

---

## Objective

One sentence: what this feature does and why.

## User Story

As [who], I want [what], so that [why].

## Acceptance Criteria

Each item must be independently testable:

- [ ] AC1: [Specific, measurable outcome]
- [ ] AC2: [Specific, measurable outcome]
- [ ] AC3: [Specific, measurable outcome]

## Out of Scope

Explicitly list what this spec does NOT cover:

- NOT: [thing excluded]
- NOT: [thing excluded]

## Technical Notes

Implementation hints, constraints, or decisions:

- Uses `asyncio.gather()` for parallel agent calls
- Requires Alembic migration for new column
- New env var: `FEATURE_FLAG_NAME` (default: `false`)

## Affected Systems

| System | Impact |
|--------|--------|
| `backend/app/routers/` | New endpoint |
| `backend/app/services/` | New service function |
| `backend/app/models/` | Schema change |
| `frontend/src/` | New page/component |
| `backend/migrations/` | New migration |

## Dependencies

- Blocks: [spec or feature this blocks]
- Blocked by: [spec or feature this depends on]
- Related ADR: [docs/adr/NNNN-title.md]

## Validation

How to verify this is done:

```bash
# Commands to verify
cd backend && pytest tests/test_<feature>.py -v
curl http://localhost:8091/api/<endpoint>
```
