"""GitHub Actions somente leitura: falhas seguidas de deploy/CI, token nunca exposto e integração com projetos."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone

import httpx
import pytest

from app.models import Project
from app.services import github_actions, morning_projects
from app.services.github_actions import GithubConfig, GithubError

TOKEN = "github_pat_super_secreto_0123456789"
CONFIG = GithubConfig(TOKEN)
NOW = datetime(2026, 11, 16, 7, 10, tzinfo=timezone.utc)
RECENT = "2026-11-15T20:00:00Z"
OLD = "2026-11-01T20:00:00Z"
TODAY = date(2026, 11, 16)


def _run(workflow_id: int, name: str, conclusion: str | None, when: str = RECENT, path: str | None = None) -> dict:
    return {
        "id": workflow_id * 100,
        "workflow_id": workflow_id,
        "name": name,
        "path": path or f".github/workflows/{name.lower()}.yml",
        "conclusion": conclusion,
        "updated_at": when,
        "html_url": f"https://github.com/dono/repo/actions/runs/{workflow_id}",
    }


def _data(*runs: dict) -> dict:
    return {"total_count": len(runs), "workflow_runs": list(runs)}


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    yield
    monkeypatch.setattr(github_actions, "_transport", None)


def test_parse_repo_aceita_https_e_ssh_do_github_e_nada_mais():
    assert github_actions.parse_repo("https://github.com/example-user/agentsia.git") == ("example-user", "agentsia")
    assert github_actions.parse_repo("https://github.com/example-user/ScoutManager") == (
        "example-user",
        "ScoutManager",
    )
    assert github_actions.parse_repo("git@github.com:Infravision-Plus/infravision.git") == (
        "Infravision-Plus",
        "infravision",
    )
    assert github_actions.parse_repo("https://github.com/o/r/") == ("o", "r")
    for bad in (
        None,
        "",
        "https://evil.example.com/o/r",
        "https://github.com.evil.com/o/r",
        "https://github.com/o",
        "https://github.com/o/r/extra",
        "https://github.com/o/r r",
        "https://dev.azure.com/org/proj/_git/r",
        "https://github.com/../r",
    ):
        assert github_actions.parse_repo(bad) is None, bad


def test_deploy_com_2_falhas_seguidas_alerta():
    alerts = github_actions.analyze(
        _data(_run(1, "Deploy", "failure"), _run(1, "Deploy", "failure"), _run(1, "Deploy", "success")), NOW
    )

    assert alerts == [
        {"kind": "deploy", "workflow": "Deploy", "failures": 2, "url": "https://github.com/dono/repo/actions/runs/1"}
    ]


def test_uma_falha_so_ou_sucesso_depois_nao_alerta():
    assert github_actions.analyze(_data(_run(1, "Deploy", "failure"), _run(1, "Deploy", "success")), NOW) == []
    assert github_actions.analyze(_data(_run(1, "Deploy", "success"), _run(1, "Deploy", "failure")), NOW) == []


def test_cancelada_e_pulada_nao_quebram_nem_contam():
    runs = [_run(1, "Deploy", "failure"), _run(1, "Deploy", "cancelled"), _run(1, "Deploy", "failure")]

    assert github_actions.analyze(_data(*runs), NOW)[0]["failures"] == 2


def test_conta_todas_as_falhas_seguidas_e_ignora_falha_antiga():
    runs = [_run(1, "Deploy", "failure") for _ in range(4)] + [_run(1, "Deploy", "success")]
    assert github_actions.analyze(_data(*runs), NOW)[0]["failures"] == 4

    old = [_run(1, "Deploy", "failure", OLD), _run(1, "Deploy", "failure", OLD)]
    assert github_actions.analyze(_data(*old), NOW) == []


def test_ci_alerta_mas_workflow_de_outro_tipo_nao():
    runs = [
        _run(1, "CI", "failure"),
        _run(1, "CI", "failure"),
        _run(2, "Dependabot Updates", "failure"),
        _run(2, "Dependabot Updates", "failure"),
        _run(3, "Deploy produção", "failure"),
        _run(3, "Deploy produção", "timed_out"),
    ]

    alerts = github_actions.analyze(_data(*runs), NOW)

    assert [(a["kind"], a["workflow"]) for a in alerts] == [("deploy", "Deploy produção"), ("ci", "CI")]


def test_nome_do_arquivo_tambem_classifica_o_workflow():
    run = _run(7, "Pipeline", "failure", path=".github/workflows/deploy-prod.yml")

    assert github_actions.analyze(_data(run, dict(run)), NOW)[0]["kind"] == "deploy"


def test_url_fora_do_github_e_descartada_e_resposta_estranha_nao_quebra():
    run = _run(1, "Deploy", "failure") | {"html_url": "javascript:alert(1)"}

    assert github_actions.analyze(_data(run, dict(run)), NOW)[0]["url"] is None
    for odd in (None, [], {"workflow_runs": "x"}, {"workflow_runs": [1, "a", {"workflow_id": None}]}):
        assert github_actions.analyze(odd, NOW) == []


async def test_ci_alerts_faz_so_get_com_bearer_branch_e_status(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_data(_run(1, "Deploy", "failure"), _run(1, "Deploy", "failure")))

    monkeypatch.setattr(github_actions, "_transport", httpx.MockTransport(handler))
    async with github_actions.open_client() as http:
        alerts = await github_actions.ci_alerts(CONFIG, "dono", "repo", "main", http, NOW)

    request = seen[0]
    assert request.method == "GET" and request.url.host == "api.github.com"
    assert request.url.path == "/repos/dono/repo/actions/runs"
    assert request.url.params["branch"] == "main" and request.url.params["status"] == "completed"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert alerts[0]["failures"] == 2


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "recusou o token"), (403, "recusou o token"), (404, "não encontrado"), (500, "HTTP 500")],
)
async def test_erros_viram_rotulos_sem_token(monkeypatch, status, message):
    monkeypatch.setattr(
        github_actions, "_transport", httpx.MockTransport(lambda _r: httpx.Response(status, text=TOKEN))
    )
    async with github_actions.open_client() as http:
        with pytest.raises(GithubError, match=message) as info:
            await github_actions.ci_alerts(CONFIG, "dono", "repo", None, http, NOW)

    assert TOKEN not in str(info.value)


async def test_whoami_e_falhas_de_rede(monkeypatch):
    monkeypatch.setattr(
        github_actions, "_transport", httpx.MockTransport(lambda _r: httpx.Response(200, json={"login": "usuario"}))
    )
    assert await github_actions.whoami(CONFIG) == "usuario"

    def boom(_request):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(github_actions, "_transport", httpx.MockTransport(boom))
    with pytest.raises(GithubError, match="inacessível"):
        await github_actions.whoami(CONFIG)


# ---------------------------------------------------------------- integração com o top de projetos


async def _seed(session_factory, tmp_path) -> None:
    async with session_factory() as s:
        for name, provider, remote, branch in (
            ("Alfa", "github", "https://github.com/dono/alfa.git", "main"),
            ("Beta", "github", "git@github.com:dono/beta.git", None),
            ("Gama", "azure", "https://dev.azure.com/org/p/_git/gama", None),
        ):
            (tmp_path / name).mkdir()
            s.add(
                Project(
                    name=name,
                    status="active",
                    priority="high",
                    provider=provider,
                    remote=remote,
                    default_branch=branch,
                    path=str(tmp_path / name),
                )
            )
        await s.commit()


async def test_top_projects_anexa_alertas_so_com_token_e_isola_falhas(session_factory, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(morning_projects.reader, "git_summary", lambda _r: None)
    await _seed(session_factory, tmp_path)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if "/dono/beta/" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json=_data(_run(1, "Deploy", "failure"), _run(1, "Deploy", "failure")))

    monkeypatch.setattr(github_actions, "_transport", httpx.MockTransport(handler))

    async with session_factory() as s:
        without = await morning_projects.top_projects(s, TODAY)
    assert calls == [] and without["ci_configured"] is False
    assert all("ci_alerts" not in p and "ci_error" not in p for p in without["top"])

    async with session_factory() as s:
        result = await morning_projects.top_projects(s, TODAY, github=CONFIG)

    by_name = {p["name"]: p for p in result["top"]}
    assert result["ci_configured"] is True
    assert by_name["Alfa"]["ci_alerts"][0]["failures"] == 2
    assert "recurso" not in by_name["Beta"] and "não encontrado" in by_name["Beta"]["ci_error"]
    assert "ci_alerts" not in by_name["Gama"] and "ci_error" not in by_name["Gama"]  # Azure: não consulta o GitHub
    assert sorted(calls) == ["/repos/dono/alfa/actions/runs", "/repos/dono/beta/actions/runs"]
    assert TOKEN not in caplog.text


def test_fala_avisa_deploy_e_ci_com_falha():
    from app.services import morning_speech

    projects = {
        "available": True,
        "top": [
            {"name": "Magnetus", "suggestion": "x", "ci_alerts": [{"kind": "deploy", "failures": 3, "workflow": "D"}]},
            {"name": "Scout", "suggestion": "y", "ci_alerts": [{"kind": "ci", "failures": 2, "workflow": "CI"}]},
            {"name": "Outro", "suggestion": "z", "ci_alerts": [{"kind": "ci", "failures": 5, "workflow": "CI"}]},
        ],
    }

    assert morning_speech.ci_line(projects) == (
        "Atenção: o deploy do Magnetus falhou nas 3 últimas execuções. "
        "Atenção: o CI do Scout falhou nas 2 últimas execuções."
    )
    assert morning_speech.ci_line({"available": True, "top": [{"name": "A", "suggestion": "x"}]}) is None
    assert morning_speech.ci_line({"available": False}) is None
    speech = morning_speech.build_speech(
        greeting="Bom dia", name="Ana", sections={"projects": projects}, tomorrow=False, afternoon=False
    )
    assert speech.index("deploy do Magnetus") < speech.index("Sobre Magnetus")
