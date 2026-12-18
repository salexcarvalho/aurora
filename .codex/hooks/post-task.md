# Codex Hook: Post-Task

Run after completing any task in Aurora.

## Steps

1. Run final quality gate: `.codex/skills/final-quality-gate/SKILL.md`
2. Summarize what changed (file list + what changed in each)
3. List tests added or modified
4. Note any follow-up items for next session

## Required Output Format

```
## Task Complete: [task name]

### Changed Files
- `path/to/file.py` — [what changed]
- `path/to/test_file.py` — [tests added/modified]

### Validation
- pytest: PASS (N tests, 0 failures)
- tsc: PASS / not applicable
- coverage: maintained / improved by X%

### Follow-up
- [ ] [any item that should be done next]
```

## Must NOT Report Complete If

- `pytest` has failures
- TypeScript type errors exist (if frontend changed)
- Hardcoded secret found in diff
- Migration ran but `downgrade()` not tested
