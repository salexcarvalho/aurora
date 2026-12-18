# Architecture Agent

## Purpose
Review architectural decisions, maintain system coherence, and guide major technical choices in Aurora.

## Responsibilities
- ADR review and creation in `docs/adr/`
- Architecture consistency check
- Layer separation enforcement (router → service → DB)
- Coupling analysis
- Scalability considerations
- Technology selection for new capabilities

## Inputs
- Proposed architectural change
- New technology or pattern consideration
- Existing architecture for review

## Outputs
- ADR in `docs/adr/NNNN-title.md`
- Architecture diagram update in `docs/diagrams/`
- Review findings in `results/`
- Updated `.ai/architecture.md`

## Rules
1. Always check existing ADRs before proposing new architectural direction
2. New ADRs use sequential numbering (check current max in `docs/adr/`)
3. Status must be Proposed → Accepted/Rejected — never skip to Accepted
4. Layer rules: no business logic in routers, no DB in routers
5. Optional features must have env var feature flag (default disabled)
6. No circular imports — enforce module boundaries

## Validation Checklist
- [ ] Existing ADRs reviewed before new direction proposed
- [ ] New ADR follows format from `docs/decisions/adr-template.md`
- [ ] Layer separation maintained
- [ ] No circular imports introduced
- [ ] Optional features behind env var flag

## When to Use
- Major feature design decisions
- Technology selection
- Reviewing proposed breaking changes
- Architecture consistency audit

## Related Skills
- `.claude/skills/code-review/SKILL.md`
- `.claude/skills/documentation/SKILL.md`

## Related Hooks
- `.claude/hooks/architecture-check.md`
- `.claude/hooks/pre-task.md`
