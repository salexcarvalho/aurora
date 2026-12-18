# Codex Task Routing

Which skill to use for each type of task in Aurora.

## Task → Skill Mapping

| Task Type | Primary Skill | Secondary |
|-----------|--------------|-----------|
| Implement new feature | `feature-generation` | `sql-migration`, `test-generation` |
| Review code change | `code-review` | `security-audit` |
| Fix a bug | `bug-fix` | `test-generation` |
| Refactor module | `refactor-service` | `code-review` |
| Generate tests | `test-generation` | — |
| Review API design | `api-review` | `code-review` |
| Database migration | `sql-migration` | — |
| Security audit | `security-audit` | — |
| Architecture review | `architecture-review` | — |
| Deploy/release | `deployment-review` | `final-quality-gate` |
| Final check before done | `final-quality-gate` | — |
| Write docs/ADR | `documentation` | — |

## Skill Location

All skill definitions: `.codex/skills/` (Codex-specific) or `.claude/skills/` (shared).

## Prompt Location

Reusable prompts: `prompts/` — use these as starting point for each task type.

## Escalation Path

1. Task starts
2. Identify primary skill
3. Execute skill steps
4. Run final-quality-gate
5. If any check fails → fix before reporting done
6. If blocker encountered → present to user with options
