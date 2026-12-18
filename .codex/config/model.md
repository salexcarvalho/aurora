# Codex Model Configuration

## Default Model

Use the best available OpenAI Codex or GPT-4o model with code generation capability.

## Model Selection by Task

| Task | Recommended |
|------|-------------|
| Code generation | GPT-4o or latest Codex |
| Code review | GPT-4o |
| Test generation | GPT-4o |
| Refactoring | GPT-4o |
| Documentation | GPT-4o |
| Simple lookup | GPT-3.5-turbo (cost-efficient) |

## Token Budget

- Default max_tokens: 4096 for generation tasks
- Review tasks: 2048 (output is structured, not code)
- Test generation: 4096

## Temperature

- Code generation: 0.1 (deterministic, correct)
- Architecture brainstorming: 0.4 (some creativity)
- Documentation: 0.2
