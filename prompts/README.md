# Reusable Prompts

Pre-written prompts for common AI agent tasks in the Aurora project.

## Structure

```
prompts/
├── README.md              — this file
├── code-review.md         — review code changes
├── refactor.md            — refactor a module
├── feature.md             — implement a feature
├── tests.md               — generate tests
├── debug.md               — debug a bug
├── release.md             — validate a release
├── security-audit.md      — security review
├── architecture-review.md — architecture analysis
└── quality-gate.md        — final quality check
```

## How to Use

Paste the relevant prompt into your AI agent session, substituting `{PLACEHOLDERS}` with actual values. Each prompt is self-contained and includes context about Aurora conventions.

## Adding New Prompts

New prompts must:
- Use `{PLACEHOLDER}` format for variable parts
- Include the relevant Aurora context (async patterns, Pydantic v2, etc.)
- Specify expected output format
- List validation steps
