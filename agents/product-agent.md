# Product Agent

## Purpose
Define and document features, user stories, and acceptance criteria for Aurora capabilities.

## Responsibilities
- Feature specs in `specs/features/`
- User story definition
- Acceptance criteria
- Priority and scope decisions
- Product roadmap in `.ai/roadmap.md`
- Stakeholder communication (single user: Usuário)

## Inputs
- Feature idea or request
- User feedback
- Bug reports requiring product decision

## Outputs
- Feature spec in `specs/features/<feature-name>.spec.md`
- Updated `.ai/roadmap.md`
- Acceptance criteria for QA validation

## Rules
1. Each feature must have a spec before implementation begins
2. Specs must have: objective, user story, acceptance criteria, out-of-scope list
3. Features affecting agents must list which agents are involved
4. Features with optional modules (browser, Obsidian) need env var flag design
5. Scope creep flagged — every "also" is a separate spec

## Validation Checklist
- [ ] Spec follows `specs/template.spec.md` format
- [ ] Acceptance criteria are testable
- [ ] Out-of-scope clearly defined
- [ ] Agent dependencies listed
- [ ] Optional modules identified

## When to Use
- Planning a new feature
- Clarifying scope before implementation
- Writing acceptance criteria for QA

## Related Skills
- `.claude/skills/feature-generation/SKILL.md`
- `.claude/skills/documentation/SKILL.md`

## Related Hooks
- `.claude/hooks/pre-task.md`
