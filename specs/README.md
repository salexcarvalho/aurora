# Feature Specs

Feature specifications define what to build before implementation starts.

## Structure

```
specs/
├── README.md              — this file
├── template.spec.md       — template for new specs
└── features/              — one file per feature
    └── example-feature.spec.md
```

## When to Create a Spec

- Any feature that touches 2+ files or systems
- Any feature with ambiguous acceptance criteria
- Any feature that requires migration or new API endpoints

## Process

1. Copy `template.spec.md` to `specs/features/<kebab-name>.spec.md`
2. Fill in all sections
3. Review acceptance criteria — each must be independently testable
4. Implement only after spec is complete
5. Mark as `status: Implemented` when done

## Naming Convention

`<noun>-<verb>.spec.md` — e.g., `briefing-stream.spec.md`, `task-priority.spec.md`
