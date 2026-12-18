# Operational Agent Roles

This directory contains operational definitions for AI agent roles in the Aurora project. These define how AI agents (Claude, Codex, Cursor, Grok, Windsurf) should behave when acting in each role.

> Note: Aurora persona definitions (Aurora, Bússola, Pilar, etc.) live in `docs/reference/agents/`. Those define the character/personality layer. These files define the operational/engineering layer.

## Available Roles

| Role | File | Scope |
|------|------|-------|
| Backend | `backend-agent.md` | FastAPI, services, SQLAlchemy, Alembic |
| Frontend | `frontend-agent.md` | React, TypeScript, Tailwind, vitest |
| DevOps | `devops-agent.md` | Docker, env config, scripts |
| Database | `database-agent.md` | PostgreSQL, migrations, query optimization |
| Security | `security-agent.md` | Auth, permissions, input validation |
| QA | `qa-agent.md` | pytest, vitest, coverage |
| Architecture | `architecture-agent.md` | ADRs, layer design, technology selection |
| Product | `product-agent.md` | Feature specs, acceptance criteria |
| Documentation | `documentation-agent.md` | ADRs, guides, context files |
| API | `api-agent.md` | REST contracts, schemas, OpenAPI |
| UX/UI | `ux-ui-agent.md` | Component design, accessibility, animations |
| Release | `release-agent.md` | Release validation, deployment |

## How to Use

When starting a task, identify the primary role(s) needed and read the relevant agent file(s) to understand:
- What responsibilities are in scope
- What rules apply
- What the validation checklist requires

Most tasks involve 2-3 roles (e.g., a new feature: Product → Backend → QA).
