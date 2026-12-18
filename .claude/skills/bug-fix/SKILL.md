# Skill: Bug Fix

## Purpose
Investigate, reproduce, fix and test a bug with minimal blast radius.

## When to Use
- When a bug is reported or discovered
- When tests are failing unexpectedly

## Required Context
- Error message or reproduction steps
- Relevant files from `.ai/context.md`

## Inputs
- Bug description
- Stack trace or error message (if available)
- Steps to reproduce

## Steps
1. Read the error message/trace exactly
2. Identify the failing file and line
3. Read the surrounding code for context
4. Reproduce the issue (run test or curl command)
5. Identify root cause — don't assume, verify
6. Make minimal fix (smallest change that fixes the issue)
7. Write regression test that would have caught this bug
8. Run full test suite to check for regressions
9. Document fix if non-obvious cause

## Validation
- [ ] Bug reproduced before fix
- [ ] Bug no longer reproducible after fix
- [ ] Regression test added
- [ ] Full `pytest` suite passes
- [ ] Fix is minimal (no unrelated refactoring)
- [ ] Root cause documented if non-obvious

## Output Format
```
## Bug Fix

Root cause: [one sentence]
Fix: [what changed and why]
Regression test: [test name/file]
Other tests: [pass/fail counts]
```

## Safety Rules
- Fix only the bug — do not refactor surrounding code
- If root cause is in auth or security code, flag for review before applying
