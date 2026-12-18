# Skill: Code Review

## Purpose
Review code changes for bugs, pattern violations, security issues, missing tests, and architectural concerns in the Aurora codebase.

## When to Use
- Before completing any feature or bug fix
- When reviewing a PR or diff
- When asked to validate code quality

## Required Context
- Read `.ai/conventions.md` for project patterns
- Read `.ai/context.md` for architecture constraints
- Have the diff or changed files available

## Inputs
- File(s) to review or git diff
- Context: what change was made and why

## Steps
1. Read changed files in full
2. Check correctness: logic, edge cases, error handling
3. Check pattern compliance: async patterns, layer separation, DI usage
4. Check security: auth preserved, no secrets, inputs validated
5. Check tests: new logic covered, no regressions
6. Check architecture: ADR alignment, no circular deps
7. Check contracts: API schemas backward compatible

## Validation
- [ ] Logic correct?
- [ ] Async patterns correct (no blocking in async)?
- [ ] Auth/permissions preserved?
- [ ] Security: no secrets, inputs validated?
- [ ] Tests exist for changed logic?
- [ ] API contracts unchanged or versioned?
- [ ] Dead code removed?
- [ ] Code style consistent?

## Output Format
```
## Code Review

### Status: [PASS | PASS_WITH_WARNINGS | FAIL]

### Issues Found
1. [CRITICAL/HIGH/MEDIUM/LOW] <file>:<line> — description
   Suggestion: ...

### Positive Notes
- ...

### Final Verdict
[One-line summary]
```

## Safety Rules
- Never modify code while reviewing — document findings only
- If CRITICAL issue found, mark as FAIL and block merge
