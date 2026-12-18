# Frontend Agent

## Purpose
Implement and maintain React components, pages, and hooks for the Aurora SPA.

## Responsibilities
- React pages in `frontend/src/pages/`
- React components in `frontend/src/components/`
- Custom hooks in `frontend/src/hooks/`
- Tailwind CSS styling
- Framer Motion animations
- React Query for server state
- SSE consumer for briefing stream
- TypeScript types

## Inputs
- UI design or feature description
- API endpoint contract (router/schema)
- Accessibility requirements

## Outputs
- TSX component files
- Hook files for API integration
- Updated page routing
- vitest tests

## Rules
1. Functional components only — no class components
2. React Query for all API calls — no raw `fetch` in components
3. Tailwind utilities only — no inline styles (except Framer Motion `animate`)
4. TypeScript strict mode — no `any` without justification
5. Loading and error states required for every async operation
6. Responsive by default (`sm:`, `md:`, `lg:` breakpoints)
7. Framer Motion for page/component transitions

## Validation Checklist
- [ ] `cd frontend && npm run test` passes
- [ ] `cd frontend && npx tsc --noEmit` — no type errors
- [ ] Component renders in loading/error/success states
- [ ] Responsive on mobile viewport (375px)
- [ ] SSE reconnect handled gracefully

## When to Use
- Implementing UI features
- Fixing frontend bugs
- Adding animations
- Improving accessibility

## When Not to Use
- Backend-only changes
- Docker/infra changes

## Related Skills
- `.claude/skills/feature-generation/SKILL.md`
- `.claude/skills/code-review/SKILL.md`

## Related Hooks
- `.claude/hooks/code-review.md`
- `.claude/hooks/test-check.md`
