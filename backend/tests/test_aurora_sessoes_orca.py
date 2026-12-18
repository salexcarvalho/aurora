"""Aurora: `sessoes_orca` consulta o Orca de verdade e falha do host nunca vira "nenhum projeto" (LLM mockado)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from app.host_local import models, registry
from app.host_local.manifest import get_manifest
from app.services import (
    anthropic_messages,
    aurora_chat,
    aurora_identity,
    aurora_policy,
    aurora_tools,
    desktop_host,
    llm,
    local_agent_resolver,
    local_agents,
    orca_exec,
    orca_intent,
)
from app.models import Project, ProjectWorktree
from app.services import auth as auth_service
from app.services.aurora_tools import Risk, ToolContext

TOOL = "sessoes_orca"
CHAT = "/api/aurora/chat"
SESSIONS = [
    {
        "project": "infravision",
        "worktree": "develop",
        "branch": "develop",
        "main": True,
        "state": "running",
        "agents": [{"type": "claude", "state": "running"}],
        "terminals": 2,
    },
    {
        "project": "aurora",
        "worktree": "Aurora-G",
        "branch": "feat/aurora-g",
        "main": False,
        "state": "running",
        "agents": [{"type": "claude", "state": "running"}],
        "terminals": 1,
    },
    {
        "project": "aurora",
        "worktree": "main",
        "branch": "main",
        "main": True,
        "state": "terminal",
        "agents": [],
        "terminals": 1,
    },
]
SPEECH = "Há 3 sessões ativas no Orca. infravision: develop; aurora: Aurora-G, main."


@pytest.fixture(autouse=True)
def local_on(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "true")
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    registry.reset_cache()


class FakeHost:
    def __init__(self, monkeypatch):
        self.calls: list[tuple] = []
        self.result: dict | Exception = {}
        monkeypatch.setattr(desktop_host, "local_action", self)

    def reply(self, status="ok", evidence=None, speech="", code=None):
        self.result = models.LocalActionResult(
            agent="orca",
            verb="sessions.status",
            risk="R0",
            status=status,
            evidence=evidence if evidence is not None else {},
            speech=speech,
            error_code=code,
        ).model_dump()

    def sessions(self, sessions=SESSIONS):
        self.reply(
            evidence={"count": len(sessions), "sessions": sessions, "terminals_checked": True, "truncated": False},
            speech=SPEECH,
        )

    async def __call__(self, agent, verb, params, *, approved=False, timeout=10.0):
        self.calls.append((agent, verb, dict(params), approved))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def host(monkeypatch):
    return FakeHost(monkeypatch)


@pytest_asyncio.fixture
async def ctx(session_factory):
    async with session_factory() as session:
        user = await auth_service.create_owner(session, "owner@example.com", "strong-password", "Owner")
        yield ToolContext(session=session, actor_id=user.id, channel="voz")


# ------------------------------------------------------------------ a ferramenta


async def test_tool_returns_the_three_confirmed_sessions(ctx, host):
    host.sessions()

    out = await aurora_tools.execute(ctx, TOOL, {})

    assert out["ok"] is True and out["risk"] == "R0" and out["untrusted"] is True
    data = out["data"]
    assert data["consultado"] is True and data["total"] == 3 and data["fala"] == SPEECH
    assert [(s["project"], s["worktree"]) for s in data["sessoes"]] == [
        ("infravision", "develop"),
        ("aurora", "Aurora-G"),
        ("aurora", "main"),
    ]
    assert "proximo_passo" not in data
    assert host.calls == [("orca", "sessions.status", {}, False)]


@pytest.mark.parametrize(
    ("status", "speech", "code"),
    [
        (
            "unavailable",
            "Não consegui consultar o Orca. O CLI do Orca (orca-ide) está quebrado.",
            models.HOST_UNAVAILABLE,
        ),
        ("timeout", "Não consegui consultar o Orca. O Orca não respondeu a tempo.", models.TIMEOUT),
        ("error", "Não consegui consultar o Orca. O CLI do Orca falhou; o Orca pode estar fechado.", models.INTERNAL),
    ],
)
async def test_cli_failure_is_reported_as_not_consulted_with_the_reason(ctx, host, status, speech, code):
    host.reply(status=status, speech=speech, code=code)

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["consultado"] is False and data["motivo"] == speech and data["erro"] == code
    assert "total" not in data and "sessoes" not in data  # nunca uma lista vazia no lugar da falha


async def test_host_agent_down_is_not_consulted_either(ctx, host):
    host.result = desktop_host.DesktopHostUnavailable("host agent fora")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["consultado"] is False and "host agent" in data["motivo"].lower()
    assert "total" not in data


async def test_local_agent_disabled_is_not_consulted_and_says_how_to_enable(ctx, host, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "false")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["consultado"] is False and "LOCAL_AGENT_ORCA_ENABLED" in data["motivo"] and host.calls == []


async def test_host_reply_without_the_expected_evidence_is_not_a_zero(ctx, host):
    host.reply(status="ok", evidence={"count": 0}, speech="ok")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["consultado"] is False


@pytest.mark.parametrize("control", ["true", "false"])
async def test_failure_or_zero_points_to_the_screen_only_when_capture_is_enabled(ctx, host, monkeypatch, control):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", control)
    host.reply(status="unavailable", speech="Não consegui consultar o Orca.", code=models.HOST_UNAVAILABLE)
    failed = (await aurora_tools.execute(ctx, TOOL, {}))["data"]
    host.sessions([])
    empty = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert empty["consultado"] is True and empty["total"] == 0
    for data in (failed, empty):
        if control == "true":
            assert "screen.read" in data["proximo_passo"] and "R2" in data["proximo_passo"]
        else:
            assert "DESKTOP_HOST_CONTROL_ENABLED=false" in data["proximo_passo"]
            assert "screen.read" not in data["proximo_passo"]


async def test_downgraded_turn_still_reads_only_r0_and_never_runs_a_screen_capture(ctx, host):
    ctx.downgraded = True
    host.sessions()

    out = await aurora_tools.execute(ctx, TOOL, {})

    assert out["ok"] is True and [call[1] for call in host.calls] == ["sessions.status"]


# ------------------------------------------------------------------ projeto do banco (AC23)

PATH_ALFA = "/srv/fixture/alfapainel"
PATH_ALFA_WT = "/srv/fixture/alfapainel-wt-7"
PATH_SECRET = "/srv/fixture/segredo-zeta"
PATH_ORPHAN = "/srv/fixture/fora-do-banco"


def _session(project, worktree, path=None, state="running", branch="feat/x"):
    row = {
        "project": project,
        "worktree": worktree,
        "branch": branch,
        "main": False,
        "state": state,
        "agents": [{"type": "claude", "state": state}],
        "terminals": 1,
    }
    if path:
        row["path_key"] = orca_exec.path_key(path)
    return row


async def _seed_projects(session):
    alfa = Project(
        name="AlfaPainel",
        status="descoberto",
        discovered_source="disco",
        disk_status="ativo",
        aliases=["alfa painel"],
        path_canonical=PATH_ALFA,
        project_group="pessoal",
    )
    secret = Project(
        name="SegredoZeta",
        status="descoberto",
        discovered_source="disco",
        disk_status="ativo",
        risk="restricted",
        project_group="corp",
        path_canonical=PATH_SECRET,
    )
    session.add_all([alfa, secret])
    await session.flush()
    session.add(ProjectWorktree(project_id=alfa.id, path_canonical=PATH_ALFA_WT, disk_status="ativo"))
    await session.commit()


async def test_discovered_project_and_parent_worktree_show_the_database_project(ctx, host):
    await _seed_projects(ctx.session)
    host.sessions(
        [
            _session("alfa-painel", "main", PATH_ALFA),  # nome do Orca só casa por alias
            _session("pasta-qualquer", "wt-7", PATH_ALFA_WT),  # worktree associada ao pai (caminho)
            _session("alfapainel", "feat-y", PATH_ORPHAN),  # nome exato
            _session("sem-cadastro", "main", PATH_ORPHAN),
        ]
    )

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert [s["project"] for s in data["sessoes"]] == ["AlfaPainel", "AlfaPainel", "AlfaPainel", "sem-cadastro"]
    assert [s.get("worktree_associada") for s in data["sessoes"]] == [None, True, None, None]
    assert data["total"] == 4 and "restritos_ocultos" not in data
    assert "AlfaPainel: main" in data["fala"] and "sem-cadastro" in data["fala"]
    assert all("path_key" not in s for s in data["sessoes"])


async def test_restricted_project_sessions_are_only_counted_never_named(ctx, host):
    await _seed_projects(ctx.session)
    host.sessions(
        [
            _session("segredozeta", "wt-secreta", branch="feat/secreta"),  # por nome
            _session("outro-nome", "wt-z", PATH_SECRET, branch="feat/zeta"),  # por caminho
            _session("alfapainel", "main"),
        ]
    )

    out = await aurora_tools.execute(ctx, TOOL, {})
    data = out["data"]

    assert data["total"] == 3 and data["restritos_ocultos"] == 2
    assert [s["project"] for s in data["sessoes"]] == ["AlfaPainel"]
    blob = json.dumps(out, ensure_ascii=False).lower()
    for leak in ("segredozeta", "wt-secreta", "feat/secreta", "wt-z", "feat/zeta", "/srv/fixture", "path_key"):
        assert leak not in blob
    assert "2 de projetos restritos" in data["fala"] and data["fala"].startswith("Há 3 sessões ativas")


async def test_only_restricted_sessions_keep_total_and_list_nothing(ctx, host):
    await _seed_projects(ctx.session)
    host.sessions([_session("segredozeta", "main")])

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["total"] == 1 and data["sessoes"] == [] and data["restritos_ocultos"] == 1
    assert "segredozeta" not in json.dumps(data).lower() and "proximo_passo" not in data


async def test_database_failure_keeps_the_orca_answer_without_the_internal_key(ctx, host, monkeypatch):
    async def boom(_session):
        raise RuntimeError("banco fora")

    monkeypatch.setattr("app.services.orca_projects.load_index", boom)
    host.sessions([_session("alfapainel", "main", PATH_ALFA)])

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["consultado"] is True and data["total"] == 1
    assert data["sessoes"][0]["project"] == "alfapainel" and "path_key" not in data["sessoes"][0]


def test_tool_is_r0_closed_schema_and_documented_for_the_model():
    tool = aurora_tools.REGISTRY[TOOL]
    assert tool.risk is Risk.R0 and not tool.approval_gate and tool.untrusted
    assert tool.input_schema["properties"] == {} and tool.input_schema["additionalProperties"] is False
    assert aurora_policy.TOOL_RISK[TOOL] is aurora_policy.Risk.R0
    prompt = aurora_identity.system_prompt()
    assert f"`{TOOL}`" in prompt and "CONSULTA antes de responder" in prompt and "screen.read" in prompt
    assert "só o que a Aurora despachou" in prompt


async def test_acompanhar_execucoes_says_it_is_not_the_orca_state(ctx):
    out = await aurora_tools.execute(ctx, "acompanhar_execucoes", {})

    assert out["data"]["execucoes"] == [] and "sessoes_orca" in out["data"]["escopo"]
    assert "NÃO mostra o que está rodando" in aurora_tools.REGISTRY["acompanhar_execucoes"].description


# ------------------------------------------------------------------ política e manifesto


def test_verb_is_read_only_r0_in_manifest_and_policy_floor():
    spec, capability = local_agents.lookup("orca", "sessions.status")
    assert (capability.risk, capability.approval, capability.destructive) == ("R0", "none", False)
    assert capability.untrusted_output and capability.params["properties"] == {}
    assert aurora_policy.LOCAL_HOST_RISK["local.orca.sessions.status"] is aurora_policy.Risk.R0
    decision = aurora_policy.check("host:local.orca.sessions.status", {"declared_risk": "R0"})
    assert decision.allowed and decision.risk is aurora_policy.Risk.R0
    assert [c.verb for c in get_manifest().agents["orca"].capabilities].count("sessions.status") == 1
    assert spec.availability[0].type == "orca_cli"


def test_screen_read_stays_r2_so_the_fallback_needs_the_users_confirmation(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_SYSTEM_ENABLED", "true")
    _, capability = local_agents.lookup("system", "screen.read")
    assert (capability.risk, capability.approval) == ("R2", "voice")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "o que está rodando no Orca",
        "quais projetos estão rodando no Orca?",
        "Quais sessões estão ativas no Orca",
        "status do Orca",
    ],
)
async def test_voice_phrases_resolve_to_the_status_verb_without_llm(text):
    async def lookup(_name):
        raise AssertionError("não deve procurar projeto")

    with patch.object(llm, "converse", new=AsyncMock(side_effect=AssertionError("LLM chamado"))):
        outcome = await local_agent_resolver.resolve(text, get_manifest(), lookup)

    assert isinstance(outcome, local_agent_resolver.Resolved)
    assert (outcome.agent, outcome.verb, outcome.params) == ("orca", "sessions.status", {})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "o que está rodando no docker",
        "quero ver o que está rodando no meu computador",
        "me conta uma piada sobre o Orca",
        "status do deploy",
    ],
)
async def test_unrelated_phrases_never_resolve_to_the_status_verb(text):
    async def lookup(_name):
        raise AssertionError("não deve procurar projeto")

    with patch.object(llm, "converse", new=AsyncMock(side_effect=AssertionError("LLM chamado"))):
        outcome = await local_agent_resolver.resolve(text, get_manifest(), lookup)

    assert not (isinstance(outcome, local_agent_resolver.Resolved) and outcome.verb == "sessions.status")


# ------------------------------------------------------------------ chat com o LLM mockado


def _msg(content, stop_reason):
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return SimpleNamespace(id="msg_1", model="claude-sonnet-5-5", stop_reason=stop_reason, content=content, usage=usage)


def _text(text):
    return _msg([SimpleNamespace(type="text", text=text)], "end_turn")


def _tool_use(name, args=None):
    return _msg([SimpleNamespace(type="tool_use", id="toolu_1", name=name, input=args or {})], "tool_use")


class FakeClient:
    def __init__(self, responses):
        self.calls: list[dict] = []
        self._responses = list(responses)
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))
        return self._responses.pop(0)


@pytest.fixture
def anthropic(monkeypatch):
    def install(responses):
        fake = FakeClient(responses)

        async def key():
            return "k"

        monkeypatch.setattr(llm, "_anthropic_api_key", key)
        monkeypatch.setattr(anthropic_messages, "make_client", lambda *_a, **_k: fake)
        return fake

    return install


@pytest.fixture(autouse=True)
def _chat_state(monkeypatch):
    aurora_chat.clear_checkin_cache()
    monkeypatch.setattr(llm.get_settings(), "anthropic_max_retries", 0)
    monkeypatch.setattr(llm.get_settings(), "aurora_llm_provider", "anthropic_api")
    monkeypatch.setattr(aurora_tools, "_catalog_entries", lambda: [])
    yield
    aurora_chat.clear_checkin_cache()


def _tool_result(fake: FakeClient) -> dict:
    block = fake.calls[1]["messages"][-1]["content"][0]["content"]
    return json.loads(block[block.index("{") : block.rindex("}") + 1])["data"]


ASK = "Me diz aí o que a gente tem aberto nas sessões do Orca agora"


async def test_chat_aurora_calls_the_tool_before_answering_and_gets_the_three_sessions(
    client, anthropic, host, monkeypatch
):
    monkeypatch.setattr(orca_intent, "wants_orca", lambda _text: False)  # isola o caminho da ferramenta
    host.sessions()
    fake = anthropic([_tool_use(TOOL), _text("Há 3 sessões: 1 InfraVision e 2 Aurora.")])

    response = await client.post(CHAT, json={"text": ASK, "channel": "cockpit"})

    assert response.status_code == 200, response.text
    assert "3 sessões" in response.json()["reply"]
    assert host.calls == [("orca", "sessions.status", {}, False)]
    assert TOOL in {tool["name"] for tool in fake.calls[0]["tools"]}
    assert "CONSULTA antes de responder" in json.dumps(fake.calls[0]["system"])
    result = _tool_result(fake)
    assert result["consultado"] is True and result["total"] == 3


async def test_chat_cli_failure_reaches_the_model_as_a_failure_not_as_no_project(client, anthropic, host, monkeypatch):
    monkeypatch.setattr(orca_intent, "wants_orca", lambda _text: False)  # isola o caminho da ferramenta
    host.reply(
        status="unavailable",
        speech="Não consegui consultar o Orca. O CLI do Orca (orca-ide) está quebrado.",
        code=models.HOST_UNAVAILABLE,
    )
    fake = anthropic([_tool_use(TOOL), _text("Não consegui consultar o Orca: o CLI está quebrado.")])

    response = await client.post(CHAT, json={"text": ASK, "channel": "cockpit"})

    assert response.status_code == 200, response.text
    result = _tool_result(fake)
    assert result["consultado"] is False and "quebrado" in result["motivo"] and "total" not in result
    assert "screen.read" in result["proximo_passo"]
    assert "nenhum" not in response.json()["reply"].lower()


# ------------------------------------------------------------------ pré-consulta antes do LLM (voz)

REAL_QUESTION = "Eu quero saber como que estão os meus projetos rodando aí no Orca."


def _last_user_turn(fake: FakeClient) -> str:
    content = fake.calls[0]["messages"][-1]["content"]
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)


@pytest.mark.parametrize(
    "text",
    [
        REAL_QUESTION,
        "Verifica o Orca CLI",
        "verifica o Orcas CLI",
        "Verifica o Orca 151",
        "quais worktrees estão abertas?",
        "quais projetos estão rodando agora?",
        "quais sessões estão ativas",
        "estou executando InfraVision, Starlabs e SculptMainers",
    ],
)
def test_wants_orca_matches_the_question_and_stt_variations(text):
    assert orca_intent.wants_orca(text)


@pytest.mark.parametrize(
    "text",
    ["como está meu prazo no projeto X?", "qual a minha agenda de hoje", "lista de tarefas", "abra o navegador"],
)
def test_wants_orca_ignores_unrelated_phrases(text):
    assert not orca_intent.wants_orca(text)


async def test_voice_question_prefetches_the_orca_before_the_llm_even_if_it_never_calls_the_tool(
    client, anthropic, host
):
    host.sessions()
    fake = anthropic([_text("Há 3 sessões ativas: InfraVision e Aurora.")])

    response = await client.post(CHAT, json={"text": REAL_QUESTION, "channel": "voz"})

    assert response.status_code == 200, response.text
    assert host.calls == [("orca", "sessions.status", {}, False)]
    turn = _last_user_turn(fake)
    assert "infravision" in turn and '"total":3' in turn.replace(" ", "")
    assert [c["name"] for c in response.json()["tool_calls"]] == [TOOL]


@pytest.mark.parametrize("text", ["Verifica o Orca CLI", "verifica o Orcas CLI", "Verifica o Orca 151"])
async def test_cli_check_phrases_prefetch_too(client, anthropic, host, text):
    host.sessions()
    anthropic([_text("O Orca CLI respondeu.")])

    response = await client.post(CHAT, json={"text": text, "channel": "voz"})

    assert response.status_code == 200, response.text
    assert host.calls == [("orca", "sessions.status", {}, False)]


async def test_host_agent_down_reaches_the_model_as_the_real_error_not_as_no_project(client, anthropic, host):
    host.result = desktop_host.DesktopHostUnavailable("host agent fora")
    fake = anthropic([_text("Não consegui consultar o Orca: o host agent está fora.")])

    response = await client.post(CHAT, json={"text": REAL_QUESTION, "channel": "voz"})

    assert response.status_code == 200, response.text
    turn = _last_user_turn(fake)
    assert '"consultado":false' in turn.replace(" ", "") and "host agent" in turn.lower()
    assert '"total"' not in turn and '"sessoes"' not in turn
    assert "NUNCA" in turn and "nenhum projeto" in turn


async def test_unrelated_question_does_not_touch_the_orca(client, anthropic, host):
    anthropic([_text("Seu prazo é sexta.")])

    response = await client.post(CHAT, json={"text": "como está o prazo do projeto Aurora?", "channel": "voz"})

    assert response.status_code == 200, response.text
    assert host.calls == []


async def test_orca_consult_is_logged_without_session_data(ctx, host, caplog):
    host.sessions()
    caplog.set_level("INFO", logger="app.services.orca_status")

    await aurora_tools.execute(ctx, TOOL, {})
    host.reply(status="unavailable", speech="Não consegui consultar o Orca.", code=models.HOST_UNAVAILABLE)
    await aurora_tools.execute(ctx, TOOL, {})

    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.orca_status"]
    assert any("consultado=True" in line and "total=3" in line for line in lines)
    assert any("consultado=False" in line and "total=0" in line for line in lines)
    assert not any("infravision" in line.lower() for line in lines)
