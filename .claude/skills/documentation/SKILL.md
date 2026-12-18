# Skill: Documentation

## Purpose
Create or update project documentation to match current system state.

## When to Use
- After implementing a significant feature
- When documentation is stale or missing
- When asked to document a module or decision

## Inputs
- What to document: module / decision / setup / API

## Steps
1. Read existing documentation to avoid duplication
2. Read source code to extract accurate information
3. Write documentation that answers: what, why, how to use
4. For ADRs: follow `docs/decisions/adr-template.md` format
5. For feature specs: follow `specs/template.spec.md`
6. For setup docs: verify commands actually work
7. For API docs: use OpenAPI docstrings on FastAPI routes

## Validation
- [ ] Commands in docs tested and working
- [ ] No outdated information (check against current code)
- [ ] No sensitive data in docs
- [ ] ADRs numbered sequentially
- [ ] Existing docs not overwritten without review

## Output Format
New or updated documentation file(s) with clear content.

## Safety Rules
- Never put secrets or real credentials in documentation
- Don't document internal implementation details that change frequently — document behavior and contracts
