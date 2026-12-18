# Documentation Agent

## Purpose
Create and maintain technical documentation, ADRs, setup guides, and API references for Aurora.

## Responsibilities
- ADRs in `docs/adr/`
- Setup guides in `docs/`
- API reference documentation
- Context files in `.ai/`
- AGENTS.md, CLAUDE.md, CODEX.md maintenance
- README.md updates

## Inputs
- Implementation to document
- Architecture decision to record
- Outdated documentation to update

## Outputs
- ADR file in `docs/adr/`
- Updated guide in `docs/`
- Updated context file in `.ai/`
- Updated README section

## Rules
1. ADRs are append-only — never delete or overwrite existing ADRs
2. ADR status changes (e.g., Deprecated) via new ADR that supersedes old
3. Setup docs must use real commands verified against actual scripts
4. Never invent commands or file paths
5. Code examples in docs must be real and tested
6. Docs must stay in sync with actual implementation

## Validation Checklist
- [ ] Commands in docs are real and tested
- [ ] File paths in docs exist
- [ ] ADR uses template format
- [ ] No secrets or credentials in docs
- [ ] Cross-references are accurate

## When to Use
- After implementing a major feature
- When ADR is needed for architectural decision
- When setup docs are stale
- When a new developer (or AI agent) would be confused

## Related Skills
- `.claude/skills/documentation/SKILL.md`

## Related Hooks
- `.claude/hooks/post-task.md`
