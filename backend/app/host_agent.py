"""Host Agent — sidecar de controle nativo rodando direto no host (Linux).

O backend principal roda em Docker e não alcança o desktop do host. Este mini
serviço roda fora do Docker e expõe APENAS as ferramentas nativas para o
backend containerizado consumir via http://host.docker.internal:8092.

Escuta só em 127.0.0.1 (+ IP de docker0 opcional) — ver host_agent_runner.
Subir com: scripts/install-host-agent.sh (systemd --user) ou scripts/run-host-agent.sh

Segurança:
- Exige DESKTOP_HOST_AGENT_TOKEN — toda requisição sem o token correto é 401.
- Sem token configurado, o serviço recusa qualquer chamada (503).
- Rotas de risco (abrir app/terminal/Claude, lançar ou rodar agente, capturar tela)
  exigem ALÉM DISSO uma aprovação assinada no header X-Aurora-Approval, emitida
  pelo backend após a confirmação do usuário (HOST_AGENT_APPROVAL_SECRET, distinto
  do token estático). Sem o segredo configurado a rota responde 403 (fail closed):
  quem só tem o token estático não executa ação de risco.
- Reusa o gate DESKTOP_HOST_CONTROL_ENABLED do desktop_host.
- Nunca loga texto OCR nem conteúdo capturado.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

import psutil
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import db as db_module
from app.config import get_settings
from app.host_local import dispatch as local_dispatch
from app.host_local import registry as local_registry
from app.host_local.manifest import get_manifest as get_local_manifest
from app.services import approval_token, aurora_policy, branding, desktop_host, git_push, git_push_rules, orca_host

logger = logging.getLogger(__name__)

# Anti-recursão: este processo É o host agent — nunca proxyar para si mesmo.
os.environ.pop("DESKTOP_HOST_AGENT_URL", None)

app = FastAPI(
    title=f"{branding.active_profile().short_name} Host Agent",
    docs_url=None,
    redoc_url=None,
)


class OpenAppBody(BaseModel):
    name_or_path: str = Field(min_length=1, max_length=500)
    cwd: str | None = Field(default=None, max_length=1000)
    prefer_wsl: bool = False


class GitStatusBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=desktop_host.GIT_STATUS_MAX_PATHS)


class ScanProjectsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_depth: int | None = Field(default=None, ge=1, le=4)
    known_paths: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        default_factory=list, max_length=desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS
    )


class OpenClaudeBody(BaseModel):
    cwd: str = Field(min_length=1, max_length=1000)


class ScreenshotBody(BaseModel):
    region: dict | None = None


class LaunchAgentBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    cwd: str = Field(min_length=1, max_length=1000)
    agent: Literal["claude", "codex"] = "claude"
    model: str | None = Field(default=None, max_length=200)


class CliChatBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    system: str | None = Field(default=None, max_length=20_000)
    agent: Literal["claude", "codex"] = "claude"
    model: str | None = Field(default=None, max_length=200)
    timeout: float = Field(default=120.0, gt=0, le=600)


class RunAgentInProjectBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    agent: Literal["claude", "codex"] = "claude"
    model: str | None = Field(default=None, max_length=200)
    timeout: float = Field(default=900.0, gt=0, le=3600)
    profile: Literal["read_only", "edit", "edit_test"] = "edit"


class RunAgentBody(LaunchAgentBody):
    # Teto de 1h: uma tarefa de código pode legitimamente demorar, mas sem
    # limite um processo travado seguraria o slot para sempre.
    timeout: float = Field(default=900.0, gt=0, le=3600)
    profile: Literal["read_only", "edit", "edit_test"] = "edit"


class OrcaDispatchBody(BaseModel):
    """Validação fina (tamanhos, prefixo de branch, effort) fica em `orca_exec.validate_dispatch`."""

    repo_path: str
    name: str
    base_branch: str
    branch: str
    prompt: str
    model: str
    effort: str


class OrcaStatusBody(BaseModel):
    worktree_path: str = Field(min_length=1, max_length=1000)


class GitPushPreviewBody(BaseModel):
    """Corpo fechado (`extra=forbid`): não há campo para force, remote, refspec nem tag."""

    model_config = ConfigDict(extra="forbid")

    worktree_path: str = Field(min_length=1, max_length=git_push_rules.MAX_PATH_CHARS)
    branch: str = Field(min_length=1, max_length=200)


class GitPushBody(GitPushPreviewBody):
    sha: str = Field(min_length=40, max_length=40)


def _check_token(provided: str | None) -> None:
    expected = os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Host agent sem DESKTOP_HOST_AGENT_TOKEN configurado — recusando chamadas.",
        )
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Token do host agent inválido.")


def _to_http(exc: desktop_host.DesktopHostError) -> HTTPException:
    if isinstance(exc, desktop_host.DesktopHostUnavailable):
        return HTTPException(status_code=503, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


async def _request_payload(request: Request) -> dict:
    """Payload que a aprovação cobre: caminho + corpo JSON (None se não houver)."""
    raw = await request.body()
    body = None
    if raw:
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
    return desktop_host.approval_payload(request.url.path, body)


async def _verify_approval(token: str | None, action: str, payload: dict) -> None:
    """Verifica a aprovação com nonce persistido (Postgres) quando habilitado; senão, em memória."""
    if not get_settings().approval_nonce_persist:
        approval_token.verify(token, action, payload)
        return
    async with db_module.SessionLocal() as session:
        await approval_token.verify_persisted(token, action, payload, session=session)


def require_approval(action: str) -> Callable[..., Awaitable[None]]:
    """Dependência de rota de risco: token estático (401/503) + política R0-R3 + aprovação assinada (403).

    A política (`aurora_policy`) decide se a ação é negada (R3) ou exige aprovação (R2); o
    prazo de 5 min e o uso único do nonce (persistido) vêm de `approval_token`.
    """

    async def dependency(
        request: Request,
        x_host_agent_token: str | None = Header(default=None),
        x_aurora_approval: str | None = Header(default=None),
    ) -> None:
        _check_token(x_host_agent_token)
        decision = aurora_policy.check(f"{aurora_policy.HOST_PREFIX}{action}")
        if decision.denied:
            logger.warning("host agent: ação %s negada pela política (%s)", action, decision.risk.value)
            raise HTTPException(status_code=403, detail=f"Política negou '{action}': {decision.reason}")
        if decision.allowed:
            return
        try:
            await _verify_approval(x_aurora_approval, action, await _request_payload(request))
        except approval_token.ApprovalNotConfigured as exc:
            logger.warning("host agent: ação %s recusada (sem segredo de aprovação)", action)
            raise HTTPException(status_code=403, detail=f"Host agent recusou a ação de risco: {exc}") from exc
        except approval_token.ApprovalError as exc:
            logger.warning("host agent: aprovação recusada para %s (%s)", action, exc.code)
            raise HTTPException(status_code=403, detail=f"Aprovação inválida para '{action}' ({exc.code}).") from exc

    return dependency


async def _local_body(request: Request) -> object:
    raw = await request.body()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Corpo JSON inválido.") from exc


async def _authorize_local(action: str, risk: str, request: Request, approval: str | None) -> None:
    """Política R0-R3 do verbo local (piso + risco do manifesto) e, em R2, aprovação assinada ligada a caminho+corpo."""
    decision = aurora_policy.check(f"{aurora_policy.HOST_PREFIX}{action}", {"declared_risk": risk})
    if decision.denied:
        logger.warning("host agent: ação %s negada pela política (%s)", action, decision.risk.value)
        raise HTTPException(status_code=403, detail=f"Política negou '{action}': {decision.reason}")
    if decision.allowed:
        return
    try:
        await _verify_approval(approval, action, await _request_payload(request))
    except approval_token.ApprovalNotConfigured as exc:
        raise HTTPException(status_code=403, detail=f"Host agent recusou a ação de risco: {exc}") from exc
    except approval_token.ApprovalError as exc:
        logger.warning("host agent: aprovação recusada para %s (%s)", action, exc.code)
        raise HTTPException(status_code=403, detail=f"Aprovação inválida para '{action}' ({exc.code}).") from exc


@app.get("/host/local/agents")
async def local_agents(x_host_agent_token: str | None = Header(default=None)) -> dict:
    _check_token(x_host_agent_token)
    if not local_registry.master_enabled():
        raise HTTPException(status_code=503, detail=local_registry.disabled_reason_master())
    return local_registry.describe(get_local_manifest())


@app.post("/host/local/{agent}/{verb}")
async def local_execute(
    agent: str,
    verb: str,
    request: Request,
    x_host_agent_token: str | None = Header(default=None),
    x_aurora_approval: str | None = Header(default=None),
) -> dict:
    """Rota genérica dos agentes locais: o manifesto decide quais verbos existem e o risco de cada um."""
    _check_token(x_host_agent_token)
    try:
        desktop_host.ensure_host_control_enabled()
        spec, capability = local_dispatch.resolve(agent, verb)
        await _authorize_local(f"local.{agent}.{verb}", capability.risk, request, x_aurora_approval)
        params = local_dispatch.check_params(capability, await _local_body(request))
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc
    except local_dispatch.RouteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    result = await local_dispatch.execute(spec, capability, params)
    return result.model_dump()


@app.get("/host/health")
async def health() -> dict:
    return {
        "status": "ok",
        "host_control_enabled": desktop_host.host_control_enabled(),
        "is_wsl": desktop_host.is_wsl(),
        # `broken` = "orca cli quebrado": o launcher sumiu e nem ORCA_CLI_COMMAND nem o shim servem (sem caminhos).
        "orca_cli": orca_host.cli_health(),
        "version": "1",
    }


@app.get("/host/capabilities")
async def capabilities(x_host_agent_token: str | None = Header(default=None)) -> dict:
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.host_capabilities()
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/open-app")
async def open_app(
    body: OpenAppBody,
    _: None = Depends(require_approval("open-app")),
) -> dict:
    try:
        return await desktop_host.open_application(body.name_or_path, cwd=body.cwd, prefer_wsl=body.prefer_wsl)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/open-claude")
async def open_claude(
    body: OpenClaudeBody,
    _: None = Depends(require_approval("open-claude")),
) -> dict:
    try:
        return await desktop_host.open_claude_code(cwd=body.cwd)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.get("/host/projects")
async def projects(x_host_agent_token: str | None = Header(default=None)) -> dict:
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.list_local_projects()
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/projects/git-status")
async def projects_git_status(
    body: GitStatusBody,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    """Status git de vários caminhos (somente leitura, sem aprovação assinada)."""
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.projects_git_status(body.paths)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/projects/scan")
async def projects_scan(
    body: ScanProjectsBody,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    """Lista repositórios git nas raízes configuradas (R0, só token estático, sem aprovação assinada).

    Rota dedicada fora do manifesto `local-agents.json`: só o backend a chama e o resultado
    (com caminhos absolutos) nunca entra no contexto do modelo.
    """
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.scan_projects(max_depth=body.max_depth, known_paths=body.known_paths)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/projects/{project_id}/open-claude")
async def open_project_in_claude(
    project_id: str,
    _: None = Depends(require_approval("open-claude")),
) -> dict:
    try:
        return await desktop_host.open_project_in_claude(project_id)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.get("/host/projects/{project_id}/summary")
async def summarize_project(
    project_id: str,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.summarize_local_project(project_id)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/launch-agent")
async def launch_agent(
    body: LaunchAgentBody,
    _: None = Depends(require_approval("launch-agent")),
) -> dict:
    try:
        return await desktop_host.launch_agent_terminal(
            prompt=body.prompt,
            cwd=body.cwd,
            agent=body.agent,
            model=body.model,
        )
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/run-agent")
async def run_agent(
    body: RunAgentBody,
    _: None = Depends(require_approval("run-agent")),
) -> dict:
    """Executa claude/codex sem janela e devolve o texto da resposta."""
    try:
        return await desktop_host.run_agent_headless(
            prompt=body.prompt,
            cwd=body.cwd,
            agent=body.agent,
            model=body.model,
            timeout=body.timeout,
            profile=body.profile,
        )
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/projects/{project_id}/run-agent")
async def run_agent_in_project(
    project_id: str,
    body: RunAgentInProjectBody,
    _: None = Depends(require_approval("run-agent")),
) -> dict:
    """Executa o agente headless num projeto resolvido por ID opaco."""
    try:
        return await desktop_host.run_agent_headless_in_project(
            project_id,
            prompt=body.prompt,
            agent=body.agent,
            model=body.model,
            timeout=body.timeout,
            profile=body.profile,
        )
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/orca/dispatch")
async def orca_dispatch(
    body: OrcaDispatchBody,
    _: None = Depends(require_approval("orca-dispatch")),
) -> dict:
    """Cria worktree nova no Orca com agente claude (só projetos `normal` do catálogo, branch `aurora/*`)."""
    try:
        return await orca_host.dispatch(body.model_dump())
    except orca_host.OrcaHostError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.http_detail) from exc


@app.post("/host/orca/status")
async def orca_status(
    body: OrcaStatusBody,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    """Estado somente leitura de uma worktree do Orca (sem aprovação assinada)."""
    _check_token(x_host_agent_token)
    try:
        return await orca_host.status(body.worktree_path)
    except orca_host.OrcaHostError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.http_detail) from exc


@app.post("/host/git/push-preview")
async def git_push_preview(
    body: GitPushPreviewBody,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    """Somente leitura (sem aprovação assinada): valida as regras do push e devolve o SHA a aprovar."""
    _check_token(x_host_agent_token)
    try:
        return await git_push.preview(body.worktree_path, body.branch)
    except git_push_rules.PushRuleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/host/git/push")
async def git_push_branch(
    body: GitPushBody,
    _: None = Depends(require_approval("git-push")),
) -> dict:
    """`git push origin <branch>` de uma branch `aurora/*` já aprovada (worktree + branch + SHA amarrados)."""
    try:
        return await git_push.execute(body.worktree_path, body.branch, body.sha)
    except git_push_rules.PushRuleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/host/cli-chat")
async def cli_chat(
    body: CliChatBody,
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    """Uma resposta de conversa pelo CLI autenticado — sem ferramentas."""
    _check_token(x_host_agent_token)
    try:
        return await desktop_host.cli_chat(
            prompt=body.prompt, agent=body.agent, model=body.model, timeout=body.timeout, system=body.system
        )
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.post("/host/screenshot")
async def screenshot(
    body: ScreenshotBody,
    _: None = Depends(require_approval("screen-capture")),
) -> dict:
    try:
        return await desktop_host.take_screenshot_and_read(body.region)
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.get("/host/read-text")
async def read_text(
    _: None = Depends(require_approval("screen-capture")),
) -> dict:
    try:
        return await desktop_host.read_screen_text()
    except desktop_host.DesktopHostError as exc:
        raise _to_http(exc) from exc


@app.get("/host/system-stats")
async def system_stats(
    x_host_agent_token: str | None = Header(default=None),
) -> dict:
    _check_token(x_host_agent_token)
    cpu = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "cpu_percent": round(cpu, 1),
        "ram_used_gb": round(mem.used / 1024**3, 1),
        "ram_total_gb": round(mem.total / 1024**3, 1),
        "ram_percent": round(mem.percent, 1),
        "disk_used_gb": round(disk.used / 1024**3, 0),
        "disk_total_gb": round(disk.total / 1024**3, 0),
        "disk_percent": round(disk.percent, 1),
        "uptime_seconds": int(time.time() - psutil.boot_time()),
    }
