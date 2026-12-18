"""Aurora V2: chat multi-turno (histórico, resumo, ferramentas), check-in e endpoints. Anthropic mockada."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, AuroraConversation, AuroraMessage, AuroraPlan, User, UserRole
from app.services import anthropic_messages, aurora_chat, aurora_identity, aurora_tools, auth, llm

BASE = "/api/aurora"
COCKPIT = "cockpit"
QUESTION = "Em qual vamos andar agora?"
PLAN_REQUEST = "Planejar testes de regressão e cobertura e2e do login"


# ------------------------------------------------------------------- dublês


def _usage(inp=10, out=5, read=0, write=0):
    return SimpleNamespace(
        input_tokens=inp, output_tokens=out, cache_read_input_tokens=read, cache_creation_input_tokens=write
    )


def _text(text, *, model="claude-sonnet-5-5", usage=None):
    return SimpleNamespace(
        id="msg_1",
        model=model,
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=text)],
        usage=usage or _usage(),
    )


def _tool_use(name, args=None, *, model="claude-sonnet-5-5"):
    return SimpleNamespace(
        id="msg_tool",
        model=model,
        stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", id="toolu_1", name=name, input=args or {})],
        usage=_usage(20, 8),
    )


class FakeClient:
    def __init__(self, responses):
        self.calls: list[dict] = []
        self._responses = list(responses)
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def anthropic(monkeypatch):
    """Instala um cliente Anthropic falso; `anthropic([...])` define as respostas roteirizadas."""

    def install(responses):
        client = FakeClient(responses)

        async def key():
            return "k"

        monkeypatch.setattr(llm, "_anthropic_api_key", key)
        monkeypatch.setattr(anthropic_messages, "make_client", lambda *_a, **_k: client)
        return client

    return install


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    aurora_chat.clear_checkin_cache()
    monkeypatch.setattr(llm.get_settings(), "anthropic_max_retries", 0)
    # Padrão novo = assinatura via CLI (ADR 0022); estes testes exercitam o caminho da API.
    monkeypatch.setattr(llm.get_settings(), "aurora_llm_provider", "anthropic_api")
    monkeypatch.setattr(aurora_tools, "_catalog_entries", lambda: [])
    yield
    aurora_chat.clear_checkin_cache()


@pytest_asyncio.fixture
async def db(session_factory):
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def owner(db):
    return await auth.create_owner(db, "owner@example.com", "strong-password", "Owner")


async def _make_user(session_factory, role: str) -> tuple[User, AsyncClient]:
    async with session_factory() as session:
        user = User(email=f"{role}@example.com", name=role, password_hash=auth.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role))
        await session.commit()
        token = auth.create_access_token(user, await auth.user_permissions(session, user.id))
    http = AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )
    return user, http


async def _messages(session, conversation_id) -> list[AuroraMessage]:
    rows = await session.execute(
        select(AuroraMessage).where(AuroraMessage.conversation_id == conversation_id).order_by(AuroraMessage.id)
    )
    return list(rows.scalars())


# ------------------------------------------------- transporte (history + cache)


async def test_run_com_history_envia_mensagens_e_marca_ultimo_bloco():
    client = FakeClient([_text("ok")])
    history = [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "olá"},
        {"role": "user", "content": "   "},
    ]
    await anthropic_messages.run(api_key="k", model="m", system="s", user="e agora?", history=history, client=client)
    messages = client.calls[0]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[1]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in messages[0]["content"][0]
    assert messages[2]["content"] == "e agora?"


async def test_run_sem_history_e_sem_cache_continua_igual():
    client = FakeClient([_text("ok"), _text("ok")])
    await anthropic_messages.run(api_key="k", model="m", system="s", user="oi", client=client)
    await anthropic_messages.run(
        api_key="k",
        model="m",
        system="s",
        user="oi",
        history=[{"role": "user", "content": "a"}],
        cache_system=False,
        client=client,
    )
    assert client.calls[0]["messages"] == [{"role": "user", "content": "oi"}]
    assert "cache_control" not in client.calls[1]["messages"][0]["content"][0]


def test_history_como_texto_para_o_cli():
    text = llm._history_as_text([{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}], "e aí?")
    assert text.index("Usuário: oi") < text.index("Aurora: olá") < text.index("e aí?")
    assert llm._history_as_text(None, "só isso") == "só isso"


# --------------------------------------------------------------------- chat


async def test_chat_executa_ferramenta_real_no_laco_e_grava_o_turno(db, owner, anthropic):
    client = anthropic([_tool_use("agora"), _text("São 14h.", usage=_usage(130, 12))])
    out = await aurora_chat.chat(db, owner, text="Que horas são?", channel=COCKPIT)

    assert out["reply"] == "São 14h."
    assert out["tool_calls"] == [{"name": "agora", "args_resumo": "", "ok": True}]
    assert out["plan_id"] is None
    assert out["cost"]["source"] == "api"
    assert (out["cost"]["input_tokens"], out["cost"]["output_tokens"]) == (150, 20)
    assert out["cost"]["usd"] is not None

    first, second = client.calls
    assert first["system"][0]["text"] == aurora_identity.system_prompt()
    assert {tool["name"] for tool in first["tools"]} >= {"agora", "criar_plano", "o_que_falta"}
    assert [m["role"] for m in first["messages"]] == ["user"]
    assert first["messages"][0]["content"].startswith("Que horas são?\n\n[Agora: ")
    tool_result = second["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and json.loads(tool_result["content"])["ok"] is True

    conversation = (await db.execute(select(AuroraConversation))).scalar_one()
    assert conversation.session_id == out["session_id"] and conversation.user_id == owner.id
    user_msg, bot_msg = await _messages(db, conversation.id)
    assert (user_msg.role, user_msg.content) == ("user", "Que horas são?")
    assert bot_msg.role == "assistant" and bot_msg.tool_calls_json == out["tool_calls"]
    assert bot_msg.cost_usd == out["cost"]["usd"] and bot_msg.tokens_est > 0


async def test_chat_criar_plano_devolve_plan_id_e_audita_sem_conteudo(db, owner, anthropic):
    anthropic([_tool_use("criar_plano", {"pedido": PLAN_REQUEST}), _text("Plano criado, aguardo sua decisão.")])
    out = await aurora_chat.chat(db, owner, text=PLAN_REQUEST, channel="voz")

    assert out["plan_id"]
    assert out["tool_calls"][0]["name"] == "criar_plano" and out["tool_calls"][0]["ok"] is True
    plan = await db.get(AuroraPlan, out["plan_id"])
    assert plan is not None and plan.status == "pending_approval"
    logs = (await db.execute(select(AuditLog).where(AuditLog.action == "aurora.tool.criar_plano"))).scalars().all()
    assert len(logs) == 1 and logs[0].actor_user_id == owner.id
    assert PLAN_REQUEST not in json.dumps(logs[0].metadata_json)
    stored = (await db.execute(select(AuroraMessage).where(AuroraMessage.role == "assistant"))).scalar_one()
    assert stored.plan_id == out["plan_id"]


async def test_chat_ferramenta_inexistente_e_args_invalidos_nao_derrubam_a_conversa(db, owner, anthropic):
    client = anthropic(
        [
            _tool_use("apagar_tudo"),
            _tool_use("criar_plano", {}),
            _text("Não consegui, mas sigo aqui."),
        ]
    )
    out = await aurora_chat.chat(db, owner, text="apaga tudo", channel=COCKPIT)

    assert out["reply"] == "Não consegui, mas sigo aqui."
    # a inexistente nem é oferecida ao modelo: volta como erro; a de args inválidos é registrada ok=false
    assert out["tool_calls"] == [{"name": "criar_plano", "args_resumo": "", "ok": False}]
    first_result = client.calls[1]["messages"][-1]["content"][0]
    assert first_result["is_error"] is True and "desconhecida" in first_result["content"]
    audited = (await db.execute(select(AuditLog).where(AuditLog.action == "aurora.tool.criar_plano"))).scalars().all()
    assert len(audited) == 1 and audited[0].status != "ok"
    assert out["plan_id"] is None


async def test_ferramenta_r2_nao_e_oferecida_nem_executavel(db, owner, anthropic, monkeypatch):
    risky = aurora_tools.AuroraTool(
        name="fazer_deploy",
        description="Faz deploy.",
        risk=aurora_tools.Risk.R2,
        input_schema=aurora_tools._schema(),
        handler=lambda _ctx, _args: None,
    )
    monkeypatch.setitem(aurora_tools.REGISTRY, "fazer_deploy", risky)
    client = anthropic([_tool_use("fazer_deploy"), _text("Isso precisa da sua aprovação.")])
    out = await aurora_chat.chat(db, owner, text="faça deploy", channel=COCKPIT)

    assert "fazer_deploy" not in {tool["name"] for tool in client.calls[0]["tools"]}
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True
    assert out["reply"] == "Isso precisa da sua aprovação."


async def test_pedido_sensivel_vai_com_aviso_mas_a_mensagem_gravada_e_a_original(db, owner, anthropic):
    client = anthropic([_text("Posso propor um plano.")])
    await aurora_chat.chat(db, owner, text="faça deploy do aurora", channel=COCKPIT)
    assert "guarda de segurança" in client.calls[0]["messages"][-1]["content"]
    assert (await db.execute(select(AuroraMessage))).scalars().first().content == "faça deploy do aurora"


async def test_segundo_turno_envia_historico_com_breakpoint_de_cache(db, owner, anthropic):
    client = anthropic([_text("Oi, Usuário."), _text("Estou bem.")])
    first = await aurora_chat.chat(db, owner, text="oi", channel=COCKPIT)
    second = await aurora_chat.chat(db, owner, text="tudo bem?", channel=COCKPIT, session_id=first["session_id"])

    assert second["session_id"] == first["session_id"]
    messages = client.calls[1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[0]["content"][0]["text"] == "oi"
    assert messages[1]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert messages[2]["content"].startswith("tudo bem?\n\n[Agora: ")
    assert len(await _messages(db, (await db.execute(select(AuroraConversation.id))).scalar_one())) == 4


async def _seed_long_conversation(db, owner, pairs=6, size=400):
    conversation = AuroraConversation(user_id=owner.id, channel=COCKPIT)
    db.add(conversation)
    await db.flush()
    for index in range(pairs):
        for role in ("user", "assistant"):
            content = f"{role}-{index} " + "x" * size
            db.add(
                AuroraMessage(
                    conversation_id=conversation.id,
                    role=role,
                    content=content,
                    tokens_est=aurora_chat.estimate_tokens(content),
                )
            )
    await db.commit()
    return conversation


async def test_historico_estourado_resume_o_antigo_com_o_modelo_fast(db, owner, anthropic, monkeypatch):
    monkeypatch.setattr(aurora_chat.get_settings(), "aurora_chat_history_tokens", 600)
    conversation = await _seed_long_conversation(db, owner)
    client = anthropic([_text("RESUMO: falamos de testes.", model="claude-haiku-5-5"), _text("Certo.")])

    out = await aurora_chat.chat(db, owner, text="e então?", channel=COCKPIT, session_id=conversation.session_id)

    summary_call, chat_call = client.calls
    assert summary_call["model"] == llm._settings.aurora_model_for("fast")
    assert "tools" not in summary_call and "user-0" in summary_call["messages"][0]["content"]
    assert out["reply"] == "Certo."
    await db.refresh(conversation)
    assert conversation.summary == "RESUMO: falamos de testes."
    assert conversation.summarized_upto_id is not None

    history = chat_call["messages"]
    assert history[0]["role"] == "user" and history[-1]["content"].startswith("e então?")
    assert history[0]["content"][0]["text"].startswith(aurora_chat.SUMMARY_HEADER)
    assert "RESUMO: falamos de testes." in history[0]["content"][0]["text"]
    sent = json.dumps(history)
    assert "user-0 " not in sent and "assistant-5" in sent
    kept = sum(len(m["content"][0]["text"]) if isinstance(m["content"], list) else 0 for m in history[:-1])
    assert kept < 600 * 4 + 1000


async def test_resumo_falhando_nao_derruba_a_conversa(db, owner, anthropic, monkeypatch):
    monkeypatch.setattr(aurora_chat.get_settings(), "aurora_chat_history_tokens", 600)
    conversation = await _seed_long_conversation(db, owner)
    anthropic([RuntimeError("boom"), _text("Segui sem resumo.")])

    out = await aurora_chat.chat(db, owner, text="e então?", channel=COCKPIT, session_id=conversation.session_id)

    assert out["reply"] == "Segui sem resumo."
    await db.refresh(conversation)
    assert conversation.summary is None and conversation.summarized_upto_id is None


async def test_sessao_de_outro_usuario_e_404_e_inexistente_tambem(db, owner, anthropic, session_factory):
    other, _http = await _make_user(session_factory, "manager")
    anthropic([_text("oi")])
    mine = await aurora_chat.chat(db, owner, text="segredo", channel=COCKPIT)
    other_user = await db.get(User, other.id)
    with pytest.raises(aurora_chat.ConversationNotFound):
        await aurora_chat.chat(db, other_user, text="espiar", channel=COCKPIT, session_id=mine["session_id"])
    with pytest.raises(aurora_chat.ConversationNotFound):
        await aurora_chat.chat(db, owner, text="oi", channel=COCKPIT, session_id="nao-existe")


@pytest.mark.parametrize("text", ["", "   ", "\x00\x00"])
async def test_texto_vazio_e_rejeitado(db, owner, text):
    with pytest.raises(aurora_chat.InvalidMessage):
        await aurora_chat.chat(db, owner, text=text, channel=COCKPIT)


async def test_texto_acima_do_limite_e_rejeitado(db, owner, monkeypatch):
    monkeypatch.setattr(aurora_chat.get_settings(), "aurora_chat_max_chars", 50)
    with pytest.raises(aurora_chat.InvalidMessage):
        await aurora_chat.chat(db, owner, text="x" * 51, channel=COCKPIT)


async def test_falha_do_llm_numa_conversa_nova_nao_deixa_conversa_orfa(db, owner, anthropic):
    anthropic([RuntimeError("boom")])
    with pytest.raises(llm.LLMUnavailable):
        await aurora_chat.chat(db, owner, text="oi", channel=COCKPIT)
    assert (await db.execute(select(AuroraConversation))).first() is None


# ------------------------------------------------------------------ check-in


def _fake_execute(results: dict, calls: list):
    async def execute(_ctx, name, args, **_kw):
        calls.append((name, args))
        value = results.get(name, {"ok": False, "tool": name, "error": "indisponível"})
        return value(args) if callable(value) else value

    return execute


def _agenda_data(*events, captured_at="2026-11-13T08:00:00-03:00"):
    return {"ok": True, "tool": "agenda", "data": {"events": list(events), "captured_at": captured_at}}


def _soon(hours: float) -> str:
    from datetime import datetime, timedelta

    from app.services import agenda_view

    return (datetime.now(agenda_view.LOCAL_TZ) + timedelta(hours=hours)).isoformat()


def _project(pid, restricted=False):
    return {"id": pid, "nome": pid.title(), aurora_tools.K_RESTRITO: restricted}


def _falta(proxima, n):
    return {
        "ok": True,
        "tool": "o_que_falta",
        "data": {aurora_tools.K_PROXIMA: proxima, aurora_tools.K_PENDENCIAS: [{"item": "i"}] * n},
    }


async def test_checkin_monta_ate_6_linhas_e_termina_com_a_pergunta(db, owner, monkeypatch):
    calls: list = []
    results = {
        "agenda": _agenda_data(
            {"title": "Daily", "start": _soon(1), "all_day": False},
            {"title": "Evento de ontem", "start": _soon(-30), "all_day": False},
            {"title": "Dia todo", "start": _soon(2), "all_day": True},
            {"title": "Longe", "start": _soon(20), "all_day": False},
        ),
        "clima_e_alertas": {
            "ok": True,
            "data": {"alerts": [{"event": "Tempestade", "area": "São Paulo"}, {"event": "Calor"}]},
        },
        "listar_projetos": {
            "ok": True,
            "data": {"projetos": [_project(p) for p in ("alfa", "beta", "gama", "delta", "cliente", "zeta")]},
        },
        "o_que_falta": lambda args: {
            "alfa": _falta("Fechar login (BACKLOG.md:3)", 1),
            "beta": _falta("Escrever e2e (STATUS.md:9)", 5),
            "gama": _falta(None, 0),
            "delta": _falta("Revisar spec (specs/1/spec.md:2)", 3),
            "zeta": _falta("Mais um (X.md:1)", 2),
        }.get(args["alias"], {"ok": False, "error": "x"}),
    }
    results["listar_projetos"]["data"]["projetos"].append(_project("cliente", restricted=True))
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute(results, calls))

    out = await aurora_chat.checkin(db, owner)

    assert out["cached"] is False and out["generated_at"]
    assert out["text"] == "\n".join(out["lines"]) and len(out["lines"]) <= 6
    assert out["lines"][0].startswith("Agenda: ") and "Daily" in out["lines"][0]
    assert "ontem" not in out["lines"][0] and "Dia todo" not in out["lines"][0] and "Longe" not in out["lines"][0]
    assert out["lines"][1] == "Alerta: Tempestade (São Paulo)."
    projects = out["lines"][2:-1]
    assert len(projects) == 3 and projects[0].startswith("Beta: Escrever e2e")  # mais pendências primeiro
    assert not any("Cliente" in line for line in out["lines"])  # restritos não entram
    assert out["lines"][-1] == QUESTION


async def test_checkin_omite_linhas_de_ferramentas_que_falham(db, owner, monkeypatch):
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute({}, []))
    out = await aurora_chat.checkin(db, owner)
    assert out["lines"] == [QUESTION]


async def test_checkin_sem_snapshot_de_agenda_nao_afirma_agenda_vazia(db, owner, monkeypatch):
    results = {"agenda": _agenda_data(captured_at=None), "clima_e_alertas": {"ok": True, "data": {"alerts": []}}}
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute(results, []))
    assert (await aurora_chat.checkin(db, owner))["lines"] == [QUESTION]


async def test_checkin_agenda_vazia_com_snapshot_diz_que_nao_ha_nada(db, owner, monkeypatch):
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute({"agenda": _agenda_data()}, []))
    out = await aurora_chat.checkin(db, owner)
    assert out["lines"][0] == "Agenda: nada marcado nas próximas 6 horas."


async def test_checkin_resposta_malformada_da_ferramenta_omite_a_linha(db, owner, monkeypatch):
    bad = {"ok": True, "data": {"events": [{"title": "x", "start": "não-é-data"}], "captured_at": "x"}}
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute({"agenda": bad}, []))
    assert (await aurora_chat.checkin(db, owner))["lines"] == [QUESTION]


async def test_checkin_cache_de_10_minutos_por_usuario(db, owner, session_factory, monkeypatch):
    calls: list = []
    monkeypatch.setattr(aurora_tools, "execute", _fake_execute({"agenda": _agenda_data()}, calls))
    clock = {"now": 1000.0}
    monkeypatch.setattr(aurora_chat.time, "monotonic", lambda: clock["now"])

    first = await aurora_chat.checkin(db, owner)
    made = len(calls)
    clock["now"] += 599
    second = await aurora_chat.checkin(db, owner)
    assert second["cached"] is True and second["generated_at"] == first["generated_at"] and len(calls) == made

    other, _http = await _make_user(session_factory, "manager")
    assert (await aurora_chat.checkin(db, await db.get(User, other.id)))["cached"] is False

    clock["now"] += 2
    assert (await aurora_chat.checkin(db, owner))["cached"] is False
    aurora_chat.clear_checkin_cache()
    assert (await aurora_chat.checkin(db, owner))["cached"] is False


async def test_checkin_com_ferramentas_reais_nao_quebra_sem_dados(db, owner):
    out = await aurora_chat.checkin(db, owner)
    assert out["lines"][-1] == QUESTION and len(out["lines"]) <= 6


# ---------------------------------------------------------------- endpoints


async def test_post_chat_formato_do_contrato(client, anthropic):
    anthropic([_tool_use("agora"), _text("Boa tarde.")])
    response = await client.post(f"{BASE}/chat", json={"text": "que horas são?", "channel": COCKPIT})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"session_id", "reply", "tool_calls", "plan_id", "plan", "cost"}
    assert body["plan"] is None
    assert set(body["cost"]) == {"usd", "input_tokens", "output_tokens", "source"}
    assert body["tool_calls"] == [{"name": "agora", "args_resumo": "", "ok": True}]

    anthropic([_text("De novo.")])
    again = await client.post(
        f"{BASE}/chat", json={"text": "e agora?", "channel": "voz", "session_id": body["session_id"]}
    )
    assert again.status_code == 200 and again.json()["session_id"] == body["session_id"]


async def test_post_chat_erros_tem_detail_em_texto(client, anthropic, monkeypatch):
    empty = await client.post(f"{BASE}/chat", json={"text": "   ", "channel": COCKPIT})
    assert empty.status_code == 422 and isinstance(empty.json()["detail"], str)
    monkeypatch.setattr(aurora_chat.get_settings(), "aurora_chat_max_chars", 10)
    long = await client.post(f"{BASE}/chat", json={"text": "x" * 11, "channel": COCKPIT})
    assert long.status_code == 422 and isinstance(long.json()["detail"], str)
    missing = await client.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT, "session_id": "nada"})
    assert missing.status_code == 404 and isinstance(missing.json()["detail"], str)


async def test_post_chat_llm_indisponivel_vira_503_amigavel(client, monkeypatch):
    async def no_key():
        return ""

    monkeypatch.setattr(llm, "_anthropic_api_key", no_key)
    response = await client.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT})
    assert response.status_code == 503
    assert response.json()["detail"] == "A Aurora não conseguiu responder agora. Tente de novo em instantes."


async def test_post_chat_orcamento_estourado_vira_503_com_mensagem(client, monkeypatch):
    async def blocked(*_a, **_k):
        raise llm.BudgetExhausted("Orçamento mensal atingido.")

    monkeypatch.setattr(llm, "converse", blocked)
    response = await client.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT})
    assert response.status_code == 503 and "Orçamento" in response.json()["detail"]


async def test_post_chat_sessao_de_outro_usuario_e_404(client, anthropic, session_factory):
    anthropic([_text("oi")])
    mine = (await client.post(f"{BASE}/chat", json={"text": "segredo", "channel": COCKPIT})).json()
    _user, manager = await _make_user(session_factory, "manager")
    async with manager:
        stolen = await manager.post(
            f"{BASE}/chat", json={"text": "espiar", "channel": COCKPIT, "session_id": mine["session_id"]}
        )
    assert stolen.status_code == 404


async def test_post_checkin_formato_do_contrato(client):
    response = await client.post(f"{BASE}/checkin", json={})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"text", "lines", "cached", "generated_at"}
    assert body["lines"][-1] == QUESTION
    assert (await client.post(f"{BASE}/checkin", json={})).json()["cached"] is True


async def test_rbac_dos_endpoints(client, session_factory):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT})).status_code == 401
        assert (await anon.post(f"{BASE}/checkin", json={})).status_code == 401
    _user, viewer = await _make_user(session_factory, "viewer")
    async with viewer:
        assert (await viewer.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT})).status_code == 403
        assert (await viewer.post(f"{BASE}/checkin", json={})).status_code == 200


# ------------------------------------------------------- timeout curto e iterações da voz


def _capture_converse(monkeypatch, *, error: Exception | None = None):
    seen: dict = {}

    async def fake_converse(**kwargs):
        seen.update(kwargs)
        if error is not None:
            raise error
        usage = SimpleNamespace(input_tokens=1, output_tokens=1, cost_usd=None)
        return SimpleNamespace(text="ok", usage=usage, source="api")

    monkeypatch.setattr(llm, "converse", fake_converse)
    return seen


def test_defaults_de_timeout_e_iteracoes_do_chat():
    settings = aurora_chat.get_settings()
    assert settings.aurora_chat_timeout_seconds == 30.0
    assert settings.aurora_voice_max_iterations == 3


async def test_voz_usa_timeout_curto_e_tres_iteracoes(db, owner, monkeypatch):
    seen = _capture_converse(monkeypatch)
    await aurora_chat.chat(db, owner, text="oi", channel="voz")
    assert seen["timeout"] == 30.0 and seen["max_iterations"] == 3


async def test_cockpit_usa_timeout_curto_e_iteracoes_padrao(db, owner, monkeypatch):
    seen = _capture_converse(monkeypatch)
    await aurora_chat.chat(db, owner, text="oi", channel=COCKPIT)
    assert seen["timeout"] == 30.0 and seen["max_iterations"] is None


@pytest.mark.parametrize(
    "error", [llm.SubscriptionError("timeout", "O CLI claude não respondeu em 30s."), TimeoutError()]
)
async def test_timeout_vira_resposta_curta_amigavel_sem_excecao(db, owner, monkeypatch, error):
    _capture_converse(monkeypatch, error=error)

    out = await aurora_chat.chat(db, owner, text="oi", channel="voz")

    assert out["reply"] == aurora_chat.TIMEOUT_REPLY
    assert out["cost"] == {"usd": None, "input_tokens": 0, "output_tokens": 0, "source": "api"}
    stored = await _messages(db, (await db.execute(select(AuroraConversation))).scalar_one().id)
    assert [m.role for m in stored] == ["user", "assistant"]


async def test_post_chat_timeout_devolve_200_e_nao_500(client, monkeypatch):
    _capture_converse(monkeypatch, error=llm.SubscriptionError("timeout", "lento"))
    response = await client.post(f"{BASE}/chat", json={"text": "oi", "channel": "voz"})
    assert response.status_code == 200 and response.json()["reply"] == aurora_chat.TIMEOUT_REPLY


async def test_falha_que_nao_e_timeout_continua_subindo(db, owner, monkeypatch):
    _capture_converse(monkeypatch, error=llm.SubscriptionError("auth", "sem login"))
    with pytest.raises(llm.SubscriptionError):
        await aurora_chat.chat(db, owner, text="oi", channel="voz")
    assert (await db.execute(select(AuroraConversation))).scalars().first() is None


@pytest.mark.parametrize("source", ["api", "cli", "claude_cli"])
async def test_post_chat_aceita_cost_source_da_assinatura_sem_500(client, monkeypatch, source):
    """Regressão: o caminho da assinatura devolve source="claude_cli"; o schema rejeitava e dava 500."""

    async def fake_chat(*_args, **_kwargs):
        return {
            "session_id": "s1",
            "reply": "ok",
            "tool_calls": [],
            "plan_id": None,
            "plan": None,
            "cost": {"usd": None, "input_tokens": 1, "output_tokens": 2, "source": source},
        }

    monkeypatch.setattr(aurora_chat, "chat", fake_chat)
    response = await client.post(f"{BASE}/chat", json={"text": "oi", "channel": COCKPIT})
    assert response.status_code == 200
    assert response.json()["cost"]["source"] == source
