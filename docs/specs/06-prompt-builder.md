# Spec 06 — Prompt Builder

Fonte: `docs/reference/IMPLEMENTATION_PLAN.md` (Fase 7), `CLAUDE_CODE_MASTER_PROMPT.md`.

Gera prompts técnicos prontos para colar no **Codex** ou no **Claude Code**.

## Entrada (`POST /api/prompts/codex` | `/claude-code`)

```json
{ "contexto":"...", "objetivo":"...",
  "arquivos":["src/...", "..."],
  "regras":["...","..."],
  "plano":"...", "criterios_aceite":"...",
  "testes":"...", "como_validar":"..." }
```

Campos opcionais são omitidos da saída se vazios. `contexto` e `objetivo` são obrigatórios.

## Saída — formato fixo

```txt
# Contexto
{contexto}

# Objetivo
{objetivo}

# Arquivos a analisar
- {arquivo 1}
- {arquivo 2}

# Regras
- {regra 1}
- {regra 2}
(inclui sempre as regras de segurança da Spec 05: não destrutivo, não commit/push/deploy sem confirmação, não coletar senha/cookie)

# Plano de implementação
{plano}

# Critérios de aceite
{criterios_aceite}

# Testes
{testes}

# Como validar
{como_validar}
```

## Diferença Codex vs Claude Code

- **Claude Code:** cabeçalho orientado a "Senior Full Stack Engineer", incentiva uso de ferramentas/edição de arquivos e verificação por etapas.
- **Codex:** mais conciso, foco em geração de diffs.

A diferença é apenas no preâmbulo e tom; o corpo estruturado é o mesmo.

## UI (tela Prompt Builder)

Formulário com os campos acima → `PromptPreview` renderiza o texto com botão "Copiar". Pode pré-preencher `contexto`/`arquivos` a partir de um projeto selecionado.

## Testes

- Campos obrigatórios ausentes → 422.
- Regras de segurança sempre presentes na saída.
- Campos vazios são omitidos.
