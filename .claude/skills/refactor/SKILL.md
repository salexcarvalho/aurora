# Skill: Refactor

## Purpose
Improve code structure, readability, or performance without changing external behavior.

## When to Use
- When code has grown complex and hard to maintain
- When duplicate logic exists across multiple services
- When asked to clean up technical debt

## Required Context
- Target file(s) to refactor
- Existing tests that prove behavior is unchanged

## Inputs
- File or module to refactor
- Specific concern (e.g., "extract common LLM retry logic", "reduce duplication in routers")

## Steps
1. Read target file completely
2. Identify existing tests — they are the contract
3. Make ONE type of change at a time (extract, rename, simplify)
4. Verify tests still pass after each change
5. Do not mix feature work with refactoring
6. Do not change public API contracts
7. Document non-obvious changes

## Validation
- [ ] All existing tests pass unchanged
- [ ] Public API signatures unchanged
- [ ] No behavior change (pure structural)
- [ ] No new imports that add dependencies
- [ ] Cleaner than before

## Safety Rules
- Separate refactor commits from feature commits
- If tests don't exist, write them FIRST before refactoring
- Never refactor auth or security code without extra review
