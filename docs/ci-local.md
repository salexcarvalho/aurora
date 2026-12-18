# CI local

A validação do projeto roda **localmente**, com um único comando. Não há
workflow ativo em `.github/workflows/` e, portanto, nenhuma minutagem de
GitHub Actions é consumida.

```bash
./scripts/ci-local.sh
```

O equivalente do antigo `.github/workflows/ci.yml` é este script. O arquivo foi
removido do repositório (veja "Rollback").

## Pré-requisitos

| Ferramenta | Uso |
| --- | --- |
| `python3.12` (ou `uv` com Python 3.12 instalado) | venv isolado do backend |
| `node` 20 e `npm` | frontend (outro major gera aviso; menor que 20 falha) |
| `docker` + `docker compose` v2.24+ | Postgres 16 descartável, teste do compose e etapa `extension` (container `node:22`) |
| `curl` | checagem de `/api/health` |
| acesso à rede | instalar dependências, `pip-audit` e `npm audit`; a auditoria **não pode ser pulada**, então o CI exige rede |

O script confere tudo isso antes de começar e para com uma mensagem clara.

## O que roda, em ordem (falha cedo)

1. **backend** (venv `backend/.venv-ci`, ignorado pelo git): instala
   `requirements-dev.lock` com `--require-hashes` + `pip install --no-deps -e .`
   + `ruff==0.16.4`; `ruff check`; `ruff format --check`; `pytest` com
   `--cov=app --cov-fail-under=80` (sem marker `llm`); `pip-audit` e SBOM
   CycloneDX (`results/sbom/`, ignorado).
2. **frontend**: `npm ci`, `npm run lint`, `npm run format:check`,
   `npm run test` (vitest run), `npm run build` com `VITE_BRAND_PROFILE=neutral`
   e `npm audit --audit-level=high`.
3. **extension** (`extensions/vscode`, Node 22 em container): `npm ci`, `typecheck`,
   `lint` (ESLint + sonarjs), `vitest run`, `npm audit --audit-level=high` e o build
   do `.vsix` (`esbuild` + `vsce package`). Detalhes em "Etapa extension".
4. **migrations**: container Postgres 16 descartável (porta aleatória só em
   loopback, dados em tmpfs, rótulo `aurora-ci-local=<id>`):
   `alembic upgrade head`, `downgrade -1`, `upgrade head`.
5. **compose**: `docker compose config --quiet`, build de `backend` e `frontend`
   (perfil `neutral`), `up -d` em projeto isolado `aurora-ci-<id>`, espera
   `/api/health` (backend e via nginx do frontend) e `down -v --remove-orphans`.

### Etapa extension (Node 22 em container)

A extensão exige Node >= 22 (vitest 5 e vsce 4); o resto do script fixa o Node 20.
Em vez de trocar o Node do host, a etapa roda em um container descartável
`node:22-alpine3.22` (troque com `CI_LOCAL_EXTENSION_NODE_IMAGE`), com o uid do
usuário e sobre uma **cópia** de `extensions/vscode` em diretório temporário
(`node_modules` e `dist` reais nunca são tocados; o `.npmrc` da extensão, com
`ignore-scripts=true`, vale como no host). O `.vsix` gerado é copiado para
`results/ci-local/latest/` (ignorado pelo git). O build de distribuição
continua sendo `scripts/build-vscode-extension.sh` (ver
`docs/runbooks/estudio-extensao-vscode.md`). O container leva o rótulo
`aurora-ci-local=<id>` e é removido pelo `trap`.

### Isolamento do teste de compose

O `docker-compose.yml` fixa `container_name` (`jarvis-db`, `jarvis-kokoro`,
`jarvis-backend`, `jarvis-frontend`), portas do host (56433, 8091, 56173) e bind mounts em
`./storage`. Rodá-lo como está colidiria com a stack principal. Por isso o
script gera, em um diretório temporário (`mktemp`), um arquivo de override e um
`--env-file` mínimo:

- `container_name` removido (`!reset null`) e portas trocadas por portas
  efêmeras em `127.0.0.1` (`!override`);
- `./storage/*` substituído por volumes nomeados do próprio projeto, então o
  `storage/` real nunca é lido nem escrito;
- segredos (`POSTGRES_PASSWORD`, `AUTH_JWT_SECRET`) aleatórios por execução;
  `.env` real não é lido (`--env-file`) e o ambiente do shell é limpo (`env -i`),
  sem chaves LLM;
- uma verificação automática falha o run se `container_name` ou as portas fixas
  da stack principal aparecerem na configuração mesclada.

### Ambiente do pytest

`DATABASE_URL` aponta para o Postgres descartável, `APP_ENV=test`,
`REFERENCE_DIR=docs/reference`. Diferença em relação ao ci.yml antigo:
`AUTH_ENABLED=true` (o antigo usava `false`, o que fazia 11 testes de
autenticação falharem).

## Opções

```text
--only LISTA       só as etapas listadas (backend,frontend,extension,migrations,compose)
--skip-backend | --skip-frontend | --skip-extension | --skip-migrations | --skip-compose
--fresh-venv       recria o venv do backend
```

Exemplos: `./scripts/ci-local.sh --only backend`,
`./scripts/ci-local.sh --skip-compose`,
`./scripts/ci-local.sh --only extension`.

## Lendo os resultados

Ao final o script imprime uma tabela com status e tempo por etapa, os totais de
testes (`pytest`: passados/falhos/pulados e cobertura; `vitest`: testes
passados/falhos) e `RESULTADO: OK` ou `FALHOU`. Código de saída: `0` tudo
certo, `1` etapa falhou, `2` uso ou pré-requisito ausente. A saída completa de
cada etapa fica em `results/ci-local/latest/*.log` (ignorado pelo git).

## Auditoria de dependências (bloqueante)

`pip-audit --strict --require-hashes` roda nos cinco locks do backend
(`requirements*.lock`) e `npm audit --audit-level=high` no frontend e na extensão. Qualquer
advisory acima do limite falha o run (código 1). Não existe flag, variável ou
modo que pule a auditoria; sem rede o CI falha em vez de passar em silêncio.
Advisory sem versão corrigida não é ignorado: o run fica vermelho até haver
correção aprovada.

Estado em 2026-11-13, após a atualização: `pip-audit` sem vulnerabilidades nos
cinco locks e `npm audit` com 0 vulnerabilidades (todos os níveis). Versões
(antes -> depois): pillow 12.3.0 -> 13.0.0, cryptography 49.0.0 -> 50.0.0,
certifi 2026.6.17 -> 2026.10.18, urllib3 2.7.0 -> 2.8.0, msgpack 1.2.1 -> 1.2.3,
filelock 3.29.7 -> 4.2.1, setuptools 83.0.0 -> 84.1.0, pip 26.1.2 -> 26.2,
vite 6.4.3 -> 6.4.6, vitest e @vitest/coverage-v8 3.2.7 -> 5.1.0 (major;
corrige tinypool, RCE crítico), mais atualizações transitivas no lock do npm.
`overrides` em `frontend/package.json` força minimatch 11.0.8 só dentro de
`@typescript-eslint/typescript-estree` (fora da faixa declarada ^10.2.2, que é
vulnerável); remova-o quando o typescript-eslint publicar versão com a correção.

Extensão (`extensions/vscode`): 3 vulnerabilidades **moderadas** em `minimatch`
(GHSA-g3hv-75wg-m249, negação de serviço por amplificação de globparts), todas
transitivas de ferramental de desenvolvimento (`@vscode/vsce` e
`eslint-plugin-sonarjs`). Nada disso entra no `.vsix` (o bundle do `esbuild` só
leva o código da extensão) nem roda em produção; o limite do gate é `high`.
A correção automática (`npm audit fix --force`) rebaixa o `vsce` para a 3.x, por
isso fica documentada e reavaliada quando as dependências publicarem versão
corrigida.

## Chaves LLM

Os testes com marker `llm` chamam o provider real e **não rodam** no CI local
(`pytest -m 'not llm'`). Durante o pytest as variáveis `LLM_PROVIDER` e
`*_API_KEY` são zeradas. Para rodá-los à mão, com chave sua e custo seu:

```bash
cd backend && .venv-ci/bin/pytest -m llm
```

## Limpeza

Um `trap` em EXIT/ERR/INT/TERM remove, mesmo em falha, apenas o que o próprio
run criou (todos com o id único do run): o container `aurora-ci-pg-<id>`, o
projeto compose `aurora-ci-<id>` (containers, rede, volumes e imagens
construídas) e o diretório temporário. A stack principal (`aurora-*`) nunca é
tocada. O cache de build do Docker é reaproveitado entre execuções.

## Rollback

Para voltar ao GitHub Actions, restaure o workflow removido:

```bash
git log --diff-filter=D --oneline -- .github/workflows/ci.yml   # acha o commit
git checkout <commit>^ -- .github/workflows/ci.yml
```

Para voltar às dependências anteriores (sem auditoria limpa):

```bash
git log --oneline -- backend/requirements.lock frontend/package-lock.json   # acha o commit de deps
git revert <commit-deps-backend> <commit-deps-frontend>
```

Para reverter só o frontend de teste (vitest 5 -> 3), reverta o commit
"deps(frontend)" e rode `npm ci` em `frontend/`.
