#!/usr/bin/env bash
# CI local do Aurora: substitui o antigo .github/workflows/ci.yml.
# Roda, em ordem e falhando cedo: backend, frontend, extension, migrations e compose.
# Tudo que o script cria (container Postgres, projeto compose, temporários)
# leva o id único da execução e é removido por um trap, mesmo em falha.
# Uso: scripts/ci-local.sh --help
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly ROOT_DIR
readonly BACKEND_DIR="$ROOT_DIR/backend"
readonly FRONTEND_DIR="$ROOT_DIR/frontend"
readonly COMPOSE_FILE="$ROOT_DIR/docker-compose.yml"
readonly VENV_DIR="${CI_LOCAL_VENV:-$BACKEND_DIR/.venv-ci}"
readonly VENV_PY="$VENV_DIR/bin/python"
readonly LOG_DIR="${CI_LOCAL_LOG_DIR:-$ROOT_DIR/results/ci-local}/latest"

# Versões iguais às do antigo ci.yml.
readonly PYTHON_MINOR="3.12"
readonly NODE_MAJOR="20"
# A extensão VS Code exige Node >= 22 (vitest 5, vsce 4): a etapa roda em container,
# sem tocar no Node 20 das demais etapas. Troque a imagem com CI_LOCAL_EXTENSION_NODE_IMAGE.
readonly EXTENSION_NODE_IMAGE="${CI_LOCAL_EXTENSION_NODE_IMAGE:-node:22-alpine3.22}"
readonly EXTENSION_DIR="$ROOT_DIR/extensions/vscode"
readonly RUFF_VERSION="0.16.4"
readonly PG_IMAGE="postgres:16-alpine"
readonly COVERAGE_FLOOR="80"

readonly LOOPBACK_HOST="127.0.0.1"
readonly LABEL_KEY="aurora-ci-local"
readonly PG_USER="jarvis"
readonly PG_DB_TESTS="jarvis"
readonly PG_DB_MIGRATIONS="jarvis_migrations"
readonly WAIT_SECONDS=180
readonly ALL_STAGES=(backend frontend extension migrations compose)
readonly PASS="PASS"
readonly FAIL="FAIL"
readonly SKIP="SKIP"
readonly STAGE_BACKEND="backend"
readonly STAGE_FRONTEND="frontend"
readonly STAGE_EXTENSION="extension"
readonly STAGE_MIGRATIONS="migrations"
readonly STAGE_COMPOSE="compose"

if [[ -t 1 ]]; then
  readonly C_RED=$'\033[31m' C_GREEN=$'\033[32m' C_YELLOW=$'\033[33m' C_BOLD=$'\033[1m' C_OFF=$'\033[0m'
else
  readonly C_RED="" C_GREEN="" C_YELLOW="" C_BOLD="" C_OFF=""
fi

# ---------------------------------------------------------------- estado ----
RUN_ID=""
WORK_DIR=""
PG_NAME=""
PG_PASSWORD=""
PG_PORT=""
EXT_COPY=""
COMPOSE_PROJECT=""
COMPOSE_TOUCHED=0
VENV_READY=0
FRESH_VENV=0
START_SECONDS=$SECONDS
STEP_DETAIL=""
BACKEND_TESTS="-"
FRONTEND_TESTS="-"
EXTENSION_TESTS="-"
declare -a SELECTED=()
declare -a REC_NAME=() REC_STATUS=() REC_TIME=() REC_DETAIL=()

# --------------------------------------------------------------- helpers ----
log() { printf '%s\n' "$*"; }
info() { printf '%s==>%s %s\n' "$C_BOLD" "$C_OFF" "$*"; }
warn() { printf '%saviso:%s %s\n' "$C_YELLOW" "$C_OFF" "$*" >&2; }
die() {
  printf '%serro:%s %s\n' "$C_RED" "$C_OFF" "$*" >&2
  exit 2
}

random_hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
strip_ansi() { sed -E 's/\x1b\[[0-9;]*[A-Za-z]//g' "$1"; }
slugify() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9\n' '-'; }
in_dir() {
  local dir=$1
  shift
  cd "$dir"
  "$@"
}

usage() {
  cat <<'EOF'
Uso: scripts/ci-local.sh [opções]

Roda a validação local completa (backend, frontend, extension, migrations, compose).

  --only LISTA       roda só as etapas listadas (backend,frontend,extension,migrations,compose)
  --skip-backend     pula o backend
  --skip-frontend    pula o frontend
  --skip-extension   pula a extensão VS Code (Node 22 em container)
  --skip-migrations  pula as migrations em Postgres descartável
  --skip-compose     pula o teste do docker compose isolado
  --fresh-venv       recria o venv do backend do zero
  -h, --help         mostra esta ajuda

Código de saída: 0 tudo certo, 1 etapa falhou, 2 uso/pré-requisito.
Logs completos em results/ci-local/latest/.
EOF
}

# ------------------------------------------------------------- argumentos ----
is_stage() {
  local candidate=$1 stage
  for stage in "${ALL_STAGES[@]}"; do
    [[ $stage == "$candidate" ]] && return 0
  done
  return 1
}

parse_only() {
  local item
  local -a items=()
  SELECTED=()
  IFS=',' read -r -a items <<<"$1"
  for item in "${items[@]}"; do
    is_stage "$item" || die "etapa desconhecida em --only: '$item' (use: ${ALL_STAGES[*]})"
    SELECTED+=("$item")
  done
}

skip_stage() {
  local target=$1 stage
  local -a kept=()
  for stage in "${SELECTED[@]}"; do
    [[ $stage == "$target" ]] || kept+=("$stage")
  done
  SELECTED=("${kept[@]}")
}

parse_args() {
  SELECTED=("${ALL_STAGES[@]}")
  while (($#)); do
    case $1 in
      --only)
        (($# >= 2)) || die "--only exige uma lista"
        parse_only "$2"
        shift
        ;;
      --skip-backend) skip_stage "$STAGE_BACKEND" ;;
      --skip-frontend) skip_stage "$STAGE_FRONTEND" ;;
      --skip-extension) skip_stage "$STAGE_EXTENSION" ;;
      --skip-migrations) skip_stage "$STAGE_MIGRATIONS" ;;
      --skip-compose) skip_stage "$STAGE_COMPOSE" ;;
      --fresh-venv) FRESH_VENV=1 ;;
      -h | --help)
        usage
        exit 0
        ;;
      *) die "opção desconhecida: $1 (veja --help)" ;;
    esac
    shift
  done
}

stage_selected() {
  local stage
  for stage in "${SELECTED[@]}"; do
    [[ $stage == "$1" ]] && return 0
  done
  return 1
}

# ----------------------------------------------------- registro e resumo ----
record() { # nome status segundos detalhe
  REC_NAME+=("$1")
  REC_STATUS+=("$2")
  REC_TIME+=("$3")
  REC_DETAIL+=("${4:-}")
}

# run_step ROTULO PARSER|- COMANDO...
# Roda o comando mostrando a saída e gravando em LOG_DIR; registra o resultado
# e aborta a execução (o trap faz a limpeza) se o comando falhar.
run_step() {
  local label=$1 parser=$2 log_file rc=0 started=$SECONDS
  STEP_DETAIL=""
  shift 2
  log_file="$LOG_DIR/$(slugify "$label").log"
  info "$label"
  "$@" 2>&1 | tee "$log_file" || rc=${PIPESTATUS[0]}
  if [[ $parser != "-" ]]; then
    "$parser" "$log_file" || true
  fi
  if ((rc != 0)); then
    record "$label" "$FAIL" "$((SECONDS - started))" "${STEP_DETAIL:-código de saída $rc}"
    exit 1
  fi
  record "$label" "$PASS" "$((SECONDS - started))" "$STEP_DETAIL"
}

parse_pytest() {
  local text counts coverage
  text=$(strip_ansi "$1")
  counts=$(grep -E '^=+ .*(passed|failed|error).* in [0-9.]+s' <<<"$text" | tail -1 |
    grep -oE '[0-9]+ (passed|failed|skipped|errors?|xfailed|xpassed|warnings?)' | tr '\n' ' ' || true)
  coverage=$(grep -E '^TOTAL' <<<"$text" | tail -1 | awk '{print $NF}' || true)
  BACKEND_TESTS="${counts:-?}${coverage:+(cobertura $coverage)}"
  STEP_DETAIL=$BACKEND_TESTS
}

vitest_totals() {
  local text totals
  text=$(strip_ansi "$1")
  totals=$(grep -E '^[[:space:]]*Tests[[:space:]]' <<<"$text" | tail -1 | sed -E 's/^[[:space:]]*Tests[[:space:]]+//' || true)
  printf '%s' "${totals:-?}"
}

parse_vitest() {
  FRONTEND_TESTS=$(vitest_totals "$1")
  STEP_DETAIL=$FRONTEND_TESTS
}

parse_vitest_extension() {
  EXTENSION_TESTS=$(vitest_totals "$1")
  STEP_DETAIL=$EXTENSION_TESTS
}

print_summary() {
  local exit_code=$1 total=$((SECONDS - START_SECONDS)) i failed=0 color
  ((exit_code == 0)) || failed=1
  log ""
  log "${C_BOLD}============ Resumo do CI local (run $RUN_ID) ============${C_OFF}"
  printf '%-44s %-6s %6s  %s\n' "ETAPA" "STATUS" "TEMPO" "DETALHE"
  for i in "${!REC_NAME[@]}"; do
    case ${REC_STATUS[$i]} in
      "$PASS") color=$C_GREEN ;;
      "$FAIL") color=$C_RED failed=1 ;;
      *) color=$C_YELLOW ;;
    esac
    printf '%-44s %s%-6s%s %5ss  %s\n' "${REC_NAME[$i]}" "$color" "${REC_STATUS[$i]}" "$C_OFF" "${REC_TIME[$i]}" "${REC_DETAIL[$i]}"
  done
  log ""
  log "Testes backend (pytest):  $BACKEND_TESTS"
  log "Testes frontend (vitest): $FRONTEND_TESTS"
  log "Testes extensão (vitest): $EXTENSION_TESTS"
  log "Tempo total: ${total}s | logs: ${LOG_DIR#"$ROOT_DIR"/}"
  if ((failed)); then
    log "${C_RED}${C_BOLD}RESULTADO: FALHOU (código de saída $exit_code)${C_OFF}"
  else
    log "${C_GREEN}${C_BOLD}RESULTADO: OK${C_OFF}"
  fi
}

# ------------------------------------------------------------- pré-checagem ----
find_python() {
  local candidate
  candidate=$(command -v "python$PYTHON_MINOR" || true)
  if [[ -z $candidate ]] && command -v uv >/dev/null 2>&1; then
    candidate=$(uv python find "$PYTHON_MINOR" 2>/dev/null || true)
  fi
  [[ -n $candidate ]] || die "python$PYTHON_MINOR não encontrado (instale-o ou use 'uv python install $PYTHON_MINOR')"
  printf '%s' "$candidate"
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "'$1' não encontrado no PATH. $2"
}

preflight() {
  info "Pré-checagem de ferramentas"
  PYTHON_BIN=$(find_python)
  require_cmd curl "Necessário para checar /api/health."
  if stage_selected "$STAGE_FRONTEND"; then
    require_cmd node "Instale o Node $NODE_MAJOR."
    require_cmd npm "Instale o npm que acompanha o Node $NODE_MAJOR."
    local major
    major=$(node -p 'process.versions.node.split(".")[0]')
    ((major >= NODE_MAJOR)) || die "Node $major é anterior ao $NODE_MAJOR exigido pelo projeto."
    ((major == NODE_MAJOR)) || warn "Node $major em uso; o CI antigo e o Dockerfile usam Node $NODE_MAJOR."
  fi
  if stage_selected "$STAGE_MIGRATIONS" || stage_selected "$STAGE_COMPOSE" || stage_selected "$STAGE_BACKEND" || stage_selected "$STAGE_EXTENSION"; then
    require_cmd docker "Necessário para Postgres descartável, para o compose e para a extensão (Node 22)."
    docker info >/dev/null 2>&1 || die "o daemon do Docker não responde (docker info falhou)."
    docker compose version >/dev/null 2>&1 || die "o plugin 'docker compose' não está disponível."
  fi
  if [[ -f "$ROOT_DIR/.env" || -f "$BACKEND_DIR/.env" ]]; then
    warn ".env real encontrado: o pydantic-settings o lê durante o pytest. As chaves LLM são zeradas pelo script, mas prefira rodar em checkout sem .env."
  fi
  log "python: $("$PYTHON_BIN" --version 2>&1) | docker: $(docker --version 2>/dev/null | cut -d, -f1)"
}

# ----------------------------------------------------------------- cleanup ----
remove_by_label() { # tipo filtro
  local kind=$1 filter=$2
  local -a ids=()
  case $kind in
    container) mapfile -t ids < <(docker ps -aq --filter "$filter" 2>/dev/null || true) ;;
    volume) mapfile -t ids < <(docker volume ls -q --filter "$filter" 2>/dev/null || true) ;;
    network) mapfile -t ids < <(docker network ls -q --filter "$filter" 2>/dev/null || true) ;;
  esac
  ((${#ids[@]})) || return 0
  case $kind in
    container) docker rm -f -v "${ids[@]}" >/dev/null 2>&1 || true ;;
    volume) docker volume rm -f "${ids[@]}" >/dev/null 2>&1 || true ;;
    network) docker network rm "${ids[@]}" >/dev/null 2>&1 || true ;;
  esac
}

cleanup_compose() {
  [[ $COMPOSE_TOUCHED -eq 1 && -n $COMPOSE_PROJECT ]] || return 0
  if [[ -f "$WORK_DIR/compose.override.yml" ]]; then
    compose down -v --remove-orphans --rmi local >/dev/null 2>&1 || true
  fi
  # Rede de segurança: só recursos com o rótulo do projeto efêmero deste run.
  local filter="label=com.docker.compose.project=$COMPOSE_PROJECT"
  remove_by_label container "$filter"
  remove_by_label volume "$filter"
  remove_by_label network "$filter"
}

cleanup_postgres() {
  [[ -n $PG_NAME ]] || return 0
  remove_by_label container "label=$LABEL_KEY=$RUN_ID"
}

cleanup_extension() {
  # Container da etapa extension (normalmente já removido por --rm; rede de segurança).
  [[ -n $RUN_ID ]] || return 0
  remove_by_label container "label=$LABEL_KEY=$RUN_ID"
}

cleanup_workdir() {
  local base="${TMPDIR:-/tmp}"
  if [[ -n $WORK_DIR && $WORK_DIR == "${base%/}"/aurora-ci-local.* && -d $WORK_DIR ]]; then
    rm -rf -- "$WORK_DIR"
  fi
}

on_exit() {
  local rc=$?
  trap - EXIT ERR INT TERM
  set +e
  local started=$SECONDS
  info "Limpeza dos recursos do run $RUN_ID"
  cleanup_compose
  cleanup_postgres
  cleanup_extension
  cleanup_workdir
  record "limpeza (compose, postgres, temporários)" "$PASS" "$((SECONDS - started))" ""
  print_summary "$rc"
  exit "$rc"
}

on_error() { warn "falha na linha $1: $2"; }

# ------------------------------------------------------------------ backend ----
ensure_venv() {
  ((VENV_READY == 0)) || return 0
  if ((FRESH_VENV)) && [[ -d $VENV_DIR ]]; then
    rm -rf -- "$VENV_DIR"
  fi
  [[ -x $VENV_PY ]] || "$PYTHON_BIN" -m venv "$VENV_DIR"
  VENV_READY=1
}

install_backend_deps() {
  ensure_venv
  in_dir "$BACKEND_DIR" "$VENV_PY" -m pip install --disable-pip-version-check --upgrade pip
  in_dir "$BACKEND_DIR" "$VENV_PY" -m pip install --disable-pip-version-check --require-hashes -r requirements-dev.lock
  in_dir "$BACKEND_DIR" "$VENV_PY" -m pip install --disable-pip-version-check --no-deps -e .
  # ruff fica fora do lock de propósito (o lock é gerado com hashes e sem lint).
  in_dir "$BACKEND_DIR" "$VENV_PY" -m pip install --disable-pip-version-check "ruff==$RUFF_VERSION"
}

backend_env() {
  # Chaves LLM zeradas: o pytest padrão nunca chama provider real. AUTH_ENABLED
  # fica true (o default): a suíte testa 401/403 e falha com AUTH_ENABLED=false,
  # valor que o antigo ci.yml usava e que deixava 11 testes vermelhos.
  env "DATABASE_URL=$(pg_url "$PG_DB_TESTS")" APP_ENV=test AUTH_ENABLED=true \
    "REFERENCE_DIR=$ROOT_DIR/docs/reference" LLM_PROVIDER= ANTHROPIC_API_KEY= OPENAI_API_KEY= \
    OPENROUTER_API_KEY= NVIDIA_API_KEY= COMPATIBLE_API_KEY= "$@"
}

stage_backend() {
  start_postgres
  run_step "backend: venv e dependências (lock com hashes)" - install_backend_deps
  run_step "backend: ruff check" - in_dir "$BACKEND_DIR" "$VENV_DIR/bin/ruff" check app tests
  run_step "backend: ruff format --check" - in_dir "$BACKEND_DIR" "$VENV_DIR/bin/ruff" format --check app tests
  run_step "backend: pytest (sem marker llm)" parse_pytest \
    in_dir "$BACKEND_DIR" backend_env "$VENV_PY" -m pytest --color=no -m "not llm" \
    --cov=app --cov-report=term-missing "--cov-fail-under=$COVERAGE_FLOOR"
  run_step "backend: pip-audit" - env "PYTHON_BIN=$VENV_PY" "$ROOT_DIR/scripts/python-supply-chain.sh" audit
  run_step "backend: SBOM CycloneDX" - env "PYTHON_BIN=$VENV_PY" "$ROOT_DIR/scripts/python-supply-chain.sh" sbom
}

# ----------------------------------------------------------------- frontend ----
stage_frontend() {
  export NO_COLOR=1 CI=1 NPM_CONFIG_UPDATE_NOTIFIER=false
  run_step "frontend: npm ci" - in_dir "$FRONTEND_DIR" npm ci --no-audit --no-fund
  run_step "frontend: lint" - in_dir "$FRONTEND_DIR" npm run lint
  run_step "frontend: prettier --check" - in_dir "$FRONTEND_DIR" npm run format:check
  run_step "frontend: vitest run" parse_vitest in_dir "$FRONTEND_DIR" npm run test
  run_step "frontend: build" - in_dir "$FRONTEND_DIR" env VITE_BRAND_PROFILE=neutral npm run build
  run_step "frontend: npm audit (high)" - in_dir "$FRONTEND_DIR" npm audit --audit-level=high
}

# ---------------------------------------------------------------- extension ----
# A extensão exige Node >= 22 e o resto do script fixa o Node 20. Em vez de
# trocar o Node do host, a etapa roda em um container node:22 descartável, com o
# uid do usuário (nada fica como root), sobre uma CÓPIA do código em WORK_DIR:
# node_modules e dist reais nunca são tocados. Dentro do container o npm usa
# cache e HOME efêmeros; o .npmrc da extensão (ignore-scripts) vale como no host.
prepare_extension_copy() {
  EXT_COPY="$WORK_DIR/extension"
  mkdir -p "$EXT_COPY"
  tar --exclude=node_modules --exclude=dist -C "$EXTENSION_DIR" -cf - . | tar -C "$EXT_COPY" -xf -
}

extension_node() {
  docker run --rm --user "$(id -u):$(id -g)" --label "$LABEL_KEY=$RUN_ID" \
    -e HOME=/tmp -e npm_config_cache=/tmp/npm-cache -e NO_COLOR=1 -e CI=1 \
    -e npm_config_update_notifier=false \
    -v "$EXT_COPY:/work" -w /work "$EXTENSION_NODE_IMAGE" "$@"
}

package_extension() {
  local version vsix
  version=$(extension_node node -p "require('./package.json').version")
  vsix="dist/aurora-studio-${version}.vsix"
  extension_node sh -c "npm run --silent build && npx --no-install @vscode/vsce package --no-dependencies --out $vsix && sha256sum $vsix" ||
    return 1
  [[ -s $EXT_COPY/$vsix ]] || { warn ".vsix não foi gerado"; return 1; }
  cp -- "$EXT_COPY/$vsix" "$LOG_DIR/"
}

stage_extension() {
  prepare_extension_copy
  run_step "extension: node --version ($EXTENSION_NODE_IMAGE)" - extension_node node --version
  run_step "extension: npm ci" - extension_node npm ci --no-audit --no-fund
  run_step "extension: typecheck" - extension_node npm run typecheck
  run_step "extension: lint (eslint + sonarjs)" - extension_node npm run lint
  run_step "extension: vitest run" parse_vitest_extension extension_node npm run test
  run_step "extension: npm audit (high)" - extension_node npm audit --audit-level=high
  run_step "extension: build e .vsix (vsce package)" - package_extension
}

# ------------------------------------------------------- migrations / pg ----
pg_url() {
  printf 'postgresql+asyncpg://%s:%s@%s:%s/%s' "$PG_USER" "$PG_PASSWORD" "$LOOPBACK_HOST" "$PG_PORT" "$1"
}

pg_ready() {
  docker exec "$PG_NAME" pg_isready -h "$LOOPBACK_HOST" -U "$PG_USER" -d "$PG_DB_TESTS" >/dev/null 2>&1
}

start_postgres() {
  [[ -z $PG_NAME ]] || return 0
  local started=$SECONDS waited=0
  info "Postgres descartável ($PG_IMAGE)"
  PG_NAME="aurora-ci-pg-$RUN_ID"
  PG_PASSWORD=$(random_hex 16)
  # Dados em tmpfs: nenhum volume é criado. Porta aleatória só em loopback.
  POSTGRES_PASSWORD=$PG_PASSWORD docker run -d --name "$PG_NAME" --label "$LABEL_KEY=$RUN_ID" \
    --tmpfs /var/lib/postgresql/data -e "POSTGRES_USER=$PG_USER" -e POSTGRES_PASSWORD \
    -e "POSTGRES_DB=$PG_DB_TESTS" -p "$LOOPBACK_HOST::5432" "$PG_IMAGE" >/dev/null
  until pg_ready; do
    waited=$((waited + 1))
    if ((waited > WAIT_SECONDS)); then
      record "postgres descartável" "$FAIL" "$((SECONDS - started))" "timeout"
      exit 1
    fi
    sleep 1
  done
  PG_PORT=$(docker port "$PG_NAME" 5432/tcp | head -1 | sed -E 's/.*://')
  docker exec "$PG_NAME" psql -U "$PG_USER" -d "$PG_DB_TESTS" -v ON_ERROR_STOP=1 \
    -c "CREATE DATABASE $PG_DB_MIGRATIONS" >/dev/null
  record "postgres descartável (porta $PG_PORT)" "$PASS" "$((SECONDS - started))" "$PG_NAME"
}

migration_env() {
  env "DATABASE_URL=$(pg_url "$PG_DB_MIGRATIONS")" APP_ENV=test "$@"
}

stage_migrations() {
  start_postgres
  run_step "migrations: venv e dependências" - install_backend_deps
  local alembic_cmd=("$VENV_DIR/bin/alembic")
  run_step "migrations: upgrade head" - in_dir "$BACKEND_DIR" migration_env "${alembic_cmd[@]}" upgrade head
  run_step "migrations: downgrade -1" - in_dir "$BACKEND_DIR" migration_env "${alembic_cmd[@]}" downgrade -1
  run_step "migrations: upgrade head (de novo)" - in_dir "$BACKEND_DIR" migration_env "${alembic_cmd[@]}" upgrade head
}

# ------------------------------------------------------------------ compose ----
# O compose principal fixa container_name (jarvis-db, jarvis-kokoro...) e portas do host (8091,
# 56173...) e monta ./storage. Para não colidir com a stack em execução, o run
# usa -p aurora-ci-<id>, um override gerado em temp (container_name removido
# com !reset, portas efêmeras em loopback via !override, storage em volumes
# nomeados do próprio projeto) e um --env-file mínimo; env -i impede que
# variáveis do shell (chaves LLM etc.) vazem para o interpolation.
compose() {
  local -a pass=(PATH HOME DOCKER_HOST DOCKER_CONTEXT DOCKER_CONFIG XDG_RUNTIME_DIR TMPDIR)
  local -a args=() name
  for name in "${pass[@]}"; do
    [[ -z ${!name:-} ]] || args+=("$name=${!name}")
  done
  env -i "${args[@]}" docker compose --project-directory "$ROOT_DIR" -p "$COMPOSE_PROJECT" \
    --env-file "$WORK_DIR/compose.env" -f "$COMPOSE_FILE" -f "$WORK_DIR/compose.override.yml" "$@"
}

write_compose_files() {
  cat >"$WORK_DIR/compose.env" <<EOF
POSTGRES_PASSWORD=$(random_hex 16)
AUTH_JWT_SECRET=$(random_hex 32)
BRAND_PROFILE=neutral
EOF
  cat >"$WORK_DIR/compose.override.yml" <<EOF
services:
  db:
    container_name: !reset null
    ports: !reset []
  kokoro:
    container_name: !reset null
  backend:
    container_name: !reset null
    ports: !override
      - "$LOOPBACK_HOST::8091"
    volumes: !override
      - ci_reports:/app/storage/reports
      - ci_exports:/app/storage/exports
      - ci_whisper:/app/storage/whisper
      - ci_radar:/app/storage/radar-ia:ro
      - ci_agenda:/app/storage/agenda:ro
      - ci_alerts:/app/storage/alerts
  frontend:
    container_name: !reset null
    ports: !override
      - "$LOOPBACK_HOST::80"
volumes:
  ci_reports: {}
  ci_exports: {}
  ci_whisper: {}
  ci_radar: {}
  ci_agenda: {}
  ci_alerts: {}
EOF
}

# Garante que o config mesclado não reaproveita nomes/portas da stack real.
assert_compose_isolated() {
  compose config --format json | "$PYTHON_BIN" -I -c '
import json, sys
cfg = json.load(sys.stdin)
forbidden_ports = {"56173", "8091", "56433"}
for name, svc in cfg["services"].items():
    if svc.get("container_name"):
        sys.exit(f"{name}: container_name fixo vazou para o run isolado")
    for port in svc.get("ports", []):
        if str(port.get("published", "")) in forbidden_ports:
            sys.exit(f"{name}: porta fixa do compose principal vazou")
        if port.get("host_ip") != sys.argv[1]:
            sys.exit(f"{name}: porta fora do loopback")
print("compose isolado: sem container_name, portas efêmeras em loopback")
' "$LOOPBACK_HOST"
}

compose_port() { # serviço porta-interna
  compose port "$1" "$2" | head -1 | sed -E 's/.*://'
}

wait_for_health() {
  local url=$1 waited=0 state
  local out="$WORK_DIR/health.json"
  until curl -fsS --max-time 5 "$url" >"$out" 2>/dev/null; do
    waited=$((waited + 2))
    if ((waited > WAIT_SECONDS)); then
      warn "timeout aguardando $url"
      return 1
    fi
    state=$(docker inspect -f '{{.State.Status}}' "$(compose ps -aq backend)" 2>/dev/null || true)
    if [[ $state == "exited" || $state == "dead" ]]; then
      warn "o container do backend terminou antes de ficar saudável"
      return 1
    fi
    sleep 2
  done
  cat "$out"
}

check_compose_health() {
  local backend_port frontend_port body
  backend_port=$(compose_port backend 8091)
  frontend_port=$(compose_port frontend 80)
  log "backend em $LOOPBACK_HOST:$backend_port, frontend em $LOOPBACK_HOST:$frontend_port"
  body=$(wait_for_health "http://$LOOPBACK_HOST:$backend_port/api/health") || {
    compose logs --tail 60 backend || true
    return 1
  }
  log "$body"
  grep -q '"status":"ok"' <<<"$body" || { warn "status inesperado em /api/health"; return 1; }
  grep -q '"db":"up"' <<<"$body" || { warn "banco não está 'up' em /api/health"; return 1; }
  curl -fsS --max-time 10 "http://$LOOPBACK_HOST:$frontend_port/api/health" >/dev/null ||
    { warn "frontend (nginx) não encaminha /api/health"; return 1; }
  curl -fsS --max-time 10 "http://$LOOPBACK_HOST:$frontend_port/" >/dev/null ||
    { warn "frontend não serve /"; return 1; }
  log "backend /api/health ok e frontend servindo / e /api via nginx"
}

stage_compose() {
  COMPOSE_PROJECT="aurora-ci-$RUN_ID"
  [[ $COMPOSE_PROJECT == aurora-ci-* ]] || die "nome de projeto compose inesperado: $COMPOSE_PROJECT"
  write_compose_files
  run_step "compose: config --quiet (arquivo do projeto)" - \
    env -i PATH="$PATH" HOME="$HOME" docker compose --project-directory "$ROOT_DIR" \
    --env-file "$WORK_DIR/compose.env" -f "$COMPOSE_FILE" config --quiet
  run_step "compose: isolamento do override" - assert_compose_isolated
  COMPOSE_TOUCHED=1
  run_step "compose: build backend e frontend (perfil neutral)" - compose build backend frontend
  run_step "compose: up -d" - compose up -d
  run_step "compose: healthcheck /api/health" - check_compose_health
  run_step "compose: down -v --remove-orphans" - compose down -v --remove-orphans --rmi local
}

# --------------------------------------------------------------------- main ----
main() {
  parse_args "$@"
  ((${#SELECTED[@]})) || die "nenhuma etapa selecionada"
  RUN_ID=$(random_hex 4)
  WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/aurora-ci-local.XXXXXX")
  trap on_exit EXIT
  trap 'on_error "$LINENO" "$BASH_COMMAND"' ERR
  trap 'exit 130' INT
  trap 'exit 143' TERM
  rm -rf -- "$LOG_DIR"
  mkdir -p "$LOG_DIR"
  info "CI local Aurora | run $RUN_ID | etapas: ${SELECTED[*]}"
  preflight
  stage_selected "$STAGE_BACKEND" && stage_backend
  stage_selected "$STAGE_FRONTEND" && stage_frontend
  stage_selected "$STAGE_EXTENSION" && stage_extension
  stage_selected "$STAGE_MIGRATIONS" && stage_migrations
  stage_selected "$STAGE_COMPOSE" && stage_compose
  return 0
}

main "$@"
