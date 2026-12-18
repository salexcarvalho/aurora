# Hook: Pre-Task

## Objective
Ensure agent has full context and a clear plan before modifying any code.

## Checklist
- [ ] Read `AGENTS.md` — understand project scope and rules
- [ ] Read `CLAUDE.md` — understand coding standards and commands
- [ ] Read `.ai/context.md` — understand current architecture and constraints
- [ ] Check `specs/features/` for relevant spec if implementing a feature
- [ ] Identify all files that will be impacted
- [ ] Identify real validation commands to run after change
- [ ] Identify migration need if DB schema affected
- [ ] Assess security impact (auth, permissions, input validation)
- [ ] Estimate rollback strategy if change is risky

## Blocking Conditions

STOP and ask for clarification if:
- [ ] Context is insufficient to assess impact
- [ ] Change could delete or corrupt data without rollback
- [ ] Change could expose secrets or break auth
- [ ] Change alters a public API contract without a spec
- [ ] Schema migration has no downgrade() implemented
- [ ] Task requires disabling tests or security checks

## Required Output
Before proceeding, produce:
1. Brief summary of what will change
2. Files that will be touched
3. Validation steps planned
4. Any risks identified
