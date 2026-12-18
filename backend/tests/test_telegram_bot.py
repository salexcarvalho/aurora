"""Aurora V4 · bot do Telegram: allowlist, chat, voz, botões assinados, alertas e formatação. Sem rede."""

from __future__ import annotations

import html
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraApproval, AuroraPlan, TelegramState
from app.services import (
    aurora_alerts,
    aurora_chat,
    aurora_orchestrator,
    auth,
    stt,
    telegram_bot,
    tts_engine,
    weather_sync,
)
from app.services.aurora_catalog import get_catalog

TOKEN = "123:TEST"
SECRET = "s" * 32
CHAT = 111
STRANGER = 999
PLAN_REQUEST = "Planejar testes de regressão e cobertura e2e do login"
BRT = timezone(timedelta(hours=-3))


# ------------------------------------------------------------------- dublês


class FakeTelegram:
    """Transporte httpx falso: registra cada chamada à API e responde ok."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, bytes]] = []
        self.updates: list[dict] = []
        self.file_bytes = b"OGG-INPUT"

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/file/bot" in path:
            return httpx.Response(200, content=self.file_bytes)
        method = path.rsplit("/", 1)[-1]
        is_json = request.headers.get("content-type", "").startswith("application/json")
        body = json.loads(request.content) if is_json and request.content else {}
        self.calls.append((method, body, request.content))
        result: object = True
        if method == "getUpdates":
            result, self.updates = self.updates, []
        elif method == "getFile":
            result = {"file_path": "voice/file_1.oga"}
        return httpx.Response(200, json={"ok": True, "result": result})

    def of(self, method: str) -> list[dict]:
        return [body for name, body, _raw in self.calls if name == method]

    def raw_of(self, method: str) -> list[bytes]:
        return [raw for name, _body, raw in self.calls if name == method]


@pytest.fixture
def fake() -> FakeTelegram:
    return FakeTelegram()


@pytest_asyncio.fixture
async def bot(fake, session_factory, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "telegram_allowed_chat_ids", str(CHAT))
    monkeypatch.setattr(settings, "telegram_callback_secret", SecretStr(SECRET))
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    yield telegram_bot.TelegramBot(telegram_bot.TelegramClient(TOKEN, http))
    await http.aclose()


@pytest_asyncio.fixture
async def owner(session_factory):
    async with session_factory() as session:
        return await auth.create_owner(session, "owner@example.com", "strong-password", "Owner")


def message(text: str | None = None, *, chat: int = CHAT, sender: int | None = None, **extra) -> dict:
    body: dict = {"chat": {"id": chat}, "from": {"id": chat if sender is None else sender}, **extra}
    if text is not None:
        body["text"] = text
    return {"update_id": 1, "message": body}


def chat_result(reply: str = "ok", plan_id: str | None = None, session_id: str = "S1") -> dict:
    return {"session_id": session_id, "reply": reply, "tool_calls": [], "plan_id": plan_id, "cost": {}}


def sent_texts(fake: FakeTelegram) -> list[str]:
    return [body["text"] for body in fake.of("sendMessage")]


# ------------------------------------------------------------------- allowlist


async def test_chat_fora_da_allowlist_e_ignorado_e_auditado(bot, fake, owner, session_factory, monkeypatch):
    chat = AsyncMock(return_value=chat_result())
    monkeypatch.setattr(aurora_chat, "chat", chat)

    await bot.handle_update(message("segredo da conversa", chat=STRANGER))

    assert fake.calls == []
    chat.assert_not_awaited()
    async with session_factory() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == "telegram.denied"))).scalars().all()
    assert len(rows) == 1
    assert rows[0].metadata_json["chat_id"] == STRANGER
    assert "segredo" not in json.dumps(rows[0].metadata_json)


async def test_remetente_fora_da_allowlist_em_chat_permitido_e_ignorado(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(aurora_chat, "chat", AsyncMock(return_value=chat_result()))
    await bot.handle_update(message("oi", chat=CHAT, sender=STRANGER))
    assert fake.calls == []


async def test_auditoria_de_negado_nao_repete_em_rajada(bot, owner, session_factory):
    for _ in range(3):
        await bot.handle_update(message("x", chat=STRANGER))
    async with session_factory() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == "telegram.denied"))).scalars().all()
    assert len(rows) == 1


async def test_allowlist_vazia_nao_atende_ninguem(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_allowed_chat_ids", "")
    await bot.handle_update(message("oi"))
    assert fake.calls == []


# ------------------------------------------------------------------- texto -> chat


async def test_texto_chama_chat_no_canal_telegram_e_responde_escapado(bot, fake, owner, monkeypatch):
    chat = AsyncMock(side_effect=[chat_result("use <b> & pronto"), chat_result("segunda")])
    monkeypatch.setattr(aurora_chat, "chat", chat)

    await bot.handle_update(message("olá"))
    await bot.handle_update(message("de novo"))

    first, second = chat.await_args_list
    assert first.kwargs["channel"] == "telegram"
    assert first.kwargs["text"] == "olá"
    assert first.kwargs["session_id"] is None
    assert first.args[1].id == owner.id
    assert second.kwargs["session_id"] == "S1"  # sessão por chat reaproveitada
    texts = sent_texts(fake)
    assert texts[0] == "use &lt;b&gt; &amp; pronto"
    assert all(body["parse_mode"] == "HTML" for body in fake.of("sendMessage"))
    assert len(fake.of("sendVoice")) == 0


async def test_sessao_expirada_abre_nova_conversa(bot, fake, owner, session_factory, monkeypatch):
    async with session_factory() as session:
        session.add(TelegramState(key=f"session:{CHAT}", value="antiga"))
        await session.commit()
    chat = AsyncMock(side_effect=[aurora_chat.ConversationNotFound("x"), chat_result("nova", session_id="S2")])
    monkeypatch.setattr(aurora_chat, "chat", chat)

    await bot.handle_update(message("oi"))

    assert [c.kwargs["session_id"] for c in chat.await_args_list] == ["antiga", None]
    async with session_factory() as session:
        assert (await session.get(TelegramState, f"session:{CHAT}")).value == "S2"


# ------------------------------------------------------------------- voz


def voice_update() -> dict:
    return message(voice={"file_id": "F1", "file_size": 100})


async def test_voz_transcreve_responde_com_itálico_e_envia_voz(bot, fake, owner, monkeypatch):
    transcribe = AsyncMock(return_value=stt.Transcription(text="quero ver <agenda>", language="pt", duration_seconds=2))
    monkeypatch.setattr(stt, "transcribe", transcribe)
    chat = AsyncMock(return_value=chat_result("Você tem duas reuniões."))
    monkeypatch.setattr(aurora_chat, "chat", chat)
    synth = AsyncMock(return_value=b"OggS-FAKE")
    monkeypatch.setattr(tts_engine, "synthesize_ogg_opus", synth, raising=False)

    await bot.handle_update(voice_update())

    transcribe.assert_awaited_once_with(b"OGG-INPUT", suffix=".ogg")
    assert chat.await_args.kwargs["text"] == "quero ver <agenda>"
    first_line = sent_texts(fake)[0].split("\n")[0]
    assert first_line == "<i>quero ver &lt;agenda&gt;</i>"
    assert "Você tem duas reuniões." in sent_texts(fake)[0]
    synth.assert_awaited_once()
    voice_calls = fake.raw_of("sendVoice")
    assert len(voice_calls) == 1
    assert b"OggS-FAKE" in voice_calls[0]


async def test_voz_sem_motor_de_voz_responde_so_texto(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(stt, "transcribe", AsyncMock(return_value=stt.Transcription("oi", "pt", 1.0)))
    monkeypatch.setattr(aurora_chat, "chat", AsyncMock(return_value=chat_result("resposta")))
    monkeypatch.setattr(
        tts_engine,
        "synthesize_ogg_opus",
        AsyncMock(side_effect=tts_engine.VoiceUnavailable("sem motor")),
        raising=False,
    )

    await bot.handle_update(voice_update())

    assert len(sent_texts(fake)) == 1
    assert fake.of("sendVoice") == [] and fake.raw_of("sendVoice") == []


async def test_voz_com_stt_indisponivel_avisa_sem_chamar_chat(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(stt, "transcribe", AsyncMock(side_effect=stt.STTUnavailable("off")))
    chat = AsyncMock()
    monkeypatch.setattr(aurora_chat, "chat", chat)

    await bot.handle_update(voice_update())

    chat.assert_not_awaited()
    assert sent_texts(fake) == [telegram_bot.MSG_VOICE_FAIL]


# ------------------------------------------------------------------- botões assinados


def test_callback_cabe_em_64_bytes_e_valida():
    plan_id = "3f2b8c1e-9d4a-4c7e-8b1a-5e6f7a8b9c0d"
    data = telegram_bot.sign_callback(SECRET, telegram_bot.ACTION_APPROVE, plan_id, CHAT)
    assert data is not None and len(data.encode()) <= 64
    check = telegram_bot.verify_callback(SECRET, data, CHAT)
    assert (check.reason, check.action, check.plan_id) == (None, "a", plan_id)


def test_callback_adulterado_expirado_ou_de_outro_chat_e_rejeitado():
    plan_id = "3f2b8c1e-9d4a-4c7e-8b1a-5e6f7a8b9c0d"
    data = telegram_bot.sign_callback(SECRET, "a", plan_id, CHAT)
    action, expires, pid, mac = data.split(".")
    forged_action = telegram_bot.verify_callback(SECRET, ".".join(["r", expires, pid, mac]), CHAT)
    forged_plan = telegram_bot.verify_callback(SECRET, ".".join([action, expires, pid[:-1] + "0", mac]), CHAT)
    other_chat = telegram_bot.verify_callback(SECRET, data, CHAT + 1)
    wrong_secret = telegram_bot.verify_callback("x" * 32, data, CHAT)
    garbage = telegram_bot.verify_callback(SECRET, "lixo", CHAT)
    assert {c.reason for c in (forged_action, forged_plan, other_chat, wrong_secret, garbage)} == {"invalid"}
    old = telegram_bot.sign_callback(SECRET, "a", plan_id, CHAT, now=time.time() - 3600)
    assert telegram_bot.verify_callback(SECRET, old, CHAT).reason == "expired"


def test_plan_id_fora_do_formato_nao_gera_botao():
    assert telegram_bot.sign_callback(SECRET, "a", "x" * 60, CHAT) is None


async def make_plan(session_factory, owner) -> str:
    async with session_factory() as session:
        plan = await aurora_orchestrator.persist_plan(
            session,
            user_id=owner.id,
            request_text=PLAN_REQUEST,
            project_id=None,
            restricted=False,
            catalog=get_catalog(),
        )
        return plan.id


async def plan_status(session_factory, plan_id: str) -> tuple[str, AuroraApproval]:
    async with session_factory() as session:
        plan = await session.get(AuroraPlan, plan_id)
        approval = (await session.execute(select(AuroraApproval).where(AuroraApproval.plan_id == plan_id))).scalar_one()
        return plan.status, approval


def click(data: str, chat: int = CHAT) -> dict:
    return {
        "update_id": 2,
        "callback_query": {
            "id": "CB1",
            "from": {"id": chat},
            "data": data,
            "message": {"message_id": 7, "chat": {"id": chat}},
        },
    }


async def test_resposta_com_plano_envia_tres_botoes_assinados(bot, fake, owner, session_factory, monkeypatch):
    plan_id = await make_plan(session_factory, owner)
    monkeypatch.setattr(aurora_chat, "chat", AsyncMock(return_value=chat_result("Plano criado.", plan_id)))

    await bot.handle_update(message("planeje"))

    markup = fake.of("sendMessage")[0]["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in markup] == ["✅ Aprovar", "✏️ Ajustar", "❌ Recusar"]
    for button in markup:
        assert len(button["callback_data"].encode()) <= 64
        assert telegram_bot.verify_callback(SECRET, button["callback_data"], CHAT).plan_id == plan_id


async def test_sem_segredo_nao_envia_botoes(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_callback_secret", SecretStr(""))
    monkeypatch.setattr(aurora_chat, "chat", AsyncMock(return_value=chat_result("Plano criado.", "p-1")))

    await bot.handle_update(message("planeje"))

    assert "reply_markup" not in fake.of("sendMessage")[0]
    assert telegram_bot.MSG_PLAN_PENDING in sent_texts(fake)[0]


async def test_aprovar_valido_decide_com_origem_telegram(bot, fake, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    data = telegram_bot.sign_callback(SECRET, telegram_bot.ACTION_APPROVE, plan_id, CHAT)

    await bot.handle_update(click(data))

    status, approval = await plan_status(session_factory, plan_id)
    assert status == "approved"
    assert approval.audit_trail[-1]["event"] == "plan_approved"
    assert approval.audit_trail[-1]["source"] == "telegram"
    async with session_factory() as session:
        audit = (await session.execute(select(AuditLog).where(AuditLog.action == "aurora.plan.approved"))).scalar_one()
    assert audit.metadata_json["source"] == "telegram"
    assert fake.of("answerCallbackQuery")[0]["callback_query_id"] == "CB1"
    assert len(fake.of("editMessageReplyMarkup")) == 1


async def test_recusar_valido_recusa_o_plano(bot, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    await bot.handle_update(click(telegram_bot.sign_callback(SECRET, telegram_bot.ACTION_REJECT, plan_id, CHAT)))
    assert (await plan_status(session_factory, plan_id))[0] == "rejected"


async def test_callback_expirado_nao_executa(bot, fake, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    data = telegram_bot.sign_callback(SECRET, "a", plan_id, CHAT, now=time.time() - 3600)

    await bot.handle_update(click(data))

    assert (await plan_status(session_factory, plan_id))[0] == "pending_approval"
    answer = fake.of("answerCallbackQuery")[0]
    assert answer["text"] == telegram_bot.CALLBACK_REJECTED["expired"] and answer["show_alert"] is True


async def test_callback_adulterado_nao_executa_e_e_auditado(bot, fake, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    action, expires, pid, mac = telegram_bot.sign_callback(SECRET, "r", plan_id, CHAT).split(".")
    forged = ".".join(["a", expires, pid, mac])  # troca recusar por aprovar mantendo o MAC

    await bot.handle_update(click(forged))

    assert (await plan_status(session_factory, plan_id))[0] == "pending_approval"
    assert fake.of("answerCallbackQuery")[0]["text"] == telegram_bot.CALLBACK_REJECTED["invalid"]
    async with session_factory() as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "telegram.callback.rejected")))
            .scalars()
            .all()
        )
    assert len(rows) == 1


async def test_callback_de_chat_fora_da_allowlist_e_ignorado(bot, fake, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    data = telegram_bot.sign_callback(SECRET, "a", plan_id, STRANGER)
    await bot.handle_update(click(data, chat=STRANGER))
    assert fake.calls == []
    assert (await plan_status(session_factory, plan_id))[0] == "pending_approval"


async def test_plano_ja_decidido_avisa_sem_repetir(bot, fake, owner, session_factory):
    plan_id = await make_plan(session_factory, owner)
    data = telegram_bot.sign_callback(SECRET, "a", plan_id, CHAT)
    await bot.handle_update(click(data))
    await bot.handle_update(click(data))
    assert fake.of("answerCallbackQuery")[1]["text"] == "Esse plano já foi decidido."


async def test_ajustar_transforma_a_proxima_mensagem_em_pedido_de_ajuste(
    bot, fake, owner, session_factory, monkeypatch
):
    plan_id = await make_plan(session_factory, owner)
    chat = AsyncMock(return_value=chat_result("Novo plano."))
    monkeypatch.setattr(aurora_chat, "chat", chat)

    await bot.handle_update(click(telegram_bot.sign_callback(SECRET, "j", plan_id, CHAT)))
    chat.assert_not_awaited()
    assert (await plan_status(session_factory, plan_id))[0] == "pending_approval"
    assert telegram_bot.MSG_ADJUST_ASK in sent_texts(fake)

    await bot.handle_update(message("só o módulo de login"))
    await bot.handle_update(message("outra coisa"))

    first, second = [c.kwargs["text"] for c in chat.await_args_list]
    assert plan_id in first and "só o módulo de login" in first
    assert second == "outra coisa"


# ------------------------------------------------------------------- comandos


async def test_ajuda_e_comando_desconhecido(bot, fake, owner):
    await bot.handle_update(message("/ajuda"))
    await bot.handle_update(message("/inexistente@AuroraBot"))
    assert sent_texts(fake) == [html.escape(telegram_bot.HELP_TEXT, quote=False)] * 2


async def test_checkin_e_clima_usam_os_servicos(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(aurora_chat, "checkin", AsyncMock(return_value={"text": "linha 1\nlinha 2"}))
    weather = {
        "location": {"name": "SP"},
        "current": {"description": "Céu limpo", "temperature_c": 24.4},
        "daily": [{"date": "2026-11-14", "t_min": 15.2, "t_max": 29.6, "description": "Sol"}],
        "alerts": [{"color": "laranja", "event": "Tempestade"}],
    }
    monkeypatch.setattr(weather_sync, "build_response", AsyncMock(return_value=weather))

    await bot.handle_update(message("/checkin"))
    await bot.handle_update(message("/clima"))

    texts = sent_texts(fake)
    assert texts[0] == "linha 1\nlinha 2"
    assert "SP: Céu limpo, 24 °C" in texts[1] and "Alerta (laranja): Tempestade" in texts[1]


async def test_execucoes_sem_runs(bot, fake, owner):
    await bot.handle_update(message("/execucoes"))
    assert sent_texts(fake) == ["Nenhuma execução registrada."]


# ------------------------------------------------------------------- alertas


def write_alert(level: str, title: str, at: datetime) -> None:
    entry = {"at": at.isoformat(timespec="seconds"), "level": level, "title": title, "body": "detalhe", "source": "t"}
    target = aurora_alerts.alerts_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


async def test_alertas_primeira_execucao_nao_despeja_historico(bot, fake):
    now = datetime(2026, 11, 14, 15, 0, tzinfo=BRT)
    write_alert("urgente", "antigo", now - timedelta(hours=1))
    assert await bot.forward_alerts(now) == 0
    assert fake.calls == []


async def test_alertas_niveis_silencio_e_sem_repeticao(bot, fake):
    start = datetime(2026, 11, 14, 13, 0, tzinfo=BRT)
    await bot.forward_alerts(start)

    write_alert("info", "só informativo", start + timedelta(minutes=5))
    write_alert("importante", "tarde importante", start + timedelta(minutes=10))
    assert await bot.forward_alerts(start + timedelta(minutes=11)) == 1
    assert await bot.forward_alerts(start + timedelta(minutes=12)) == 0  # sem repetição
    assert sent_texts(fake) == ["[IMPORTANTE] tarde importante\ndetalhe"]

    night = datetime(2026, 11, 14, 23, 0, tzinfo=BRT)
    write_alert("importante", "noite importante", night)
    write_alert("urgente", "noite urgente", night + timedelta(minutes=30))
    assert await bot.forward_alerts(night + timedelta(minutes=31)) == 1
    assert await bot.forward_alerts(night + timedelta(minutes=32)) == 0
    assert sent_texts(fake)[-1] == "[URGENTE] noite urgente\ndetalhe"
    assert "noite importante" not in " ".join(sent_texts(fake))  # descartado no silêncio, nunca enviado depois


@pytest.mark.parametrize(
    ("hour", "quiet"), [(21, False), (22, True), (23, True), (0, True), (6, True), (7, False), (12, False)]
)
def test_janela_de_silencio(hour, quiet):
    assert telegram_bot.in_quiet_hours(datetime(2026, 11, 14, hour, 30, tzinfo=BRT)) is quiet


async def test_alertas_vao_so_para_chats_da_allowlist(bot, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_allowed_chat_ids", f"{CHAT},222")
    start = datetime(2026, 11, 14, 13, 0, tzinfo=BRT)
    await bot.forward_alerts(start)
    write_alert("urgente", "caiu", start + timedelta(minutes=1))
    await bot.forward_alerts(start + timedelta(minutes=2))
    assert sorted(body["chat_id"] for body in fake.of("sendMessage")) == [CHAT, 222]


# ------------------------------------------------------------------- formatação


def test_split_message_longa_respeita_limite_e_nao_parte_entidade():
    text = "\n".join(f"linha {i} com <tag> & mais texto" for i in range(600))
    chunks = telegram_bot.split_message(text)
    assert len(chunks) > 1
    assert all(len(chunk) <= 4096 for chunk in chunks)
    assert "\n".join(html.unescape(chunk) for chunk in chunks) == text


def test_split_message_linha_unica_gigante_com_caracteres_especiais():
    text = "<&>" * 3000
    chunks = telegram_bot.split_message(text)
    assert all(len(chunk) <= 4096 for chunk in chunks)
    assert "".join(html.unescape(chunk) for chunk in chunks) == text


def test_split_message_prefere_quebrar_em_espaco():
    text = ("palavra " * 700).strip()
    chunks = telegram_bot.split_message(text, 1000)
    assert all(len(chunk) <= 1000 for chunk in chunks)
    assert all(not chunk.startswith(" ") for chunk in chunks[1:])
    assert " ".join(c.strip() for c in chunks) == text


async def test_resposta_longa_vira_varios_envios_com_botoes_so_no_ultimo(bot, fake, owner, monkeypatch):
    monkeypatch.setattr(
        aurora_chat, "chat", AsyncMock(return_value=chat_result("x" * 9000, "3f2b8c1e-9d4a-4c7e-8b1a-5e6f7a8b9c0d"))
    )
    await bot.handle_update(message("longo"))
    bodies = fake.of("sendMessage")
    assert len(bodies) == 3
    assert all(len(b["text"]) <= 4096 for b in bodies)
    assert ["reply_markup" in b for b in bodies] == [False, False, True]


# ------------------------------------------------------------------- worker


async def test_poll_once_persiste_offset(bot, fake, owner, session_factory, monkeypatch):
    monkeypatch.setattr(aurora_chat, "chat", AsyncMock(return_value=chat_result()))
    fake.updates = [{**message("oi"), "update_id": 41}, {**message("tchau"), "update_id": 42}]

    assert await bot.poll_once() == 2
    assert await bot.poll_once() == 0

    async with session_factory() as session:
        assert (await session.get(TelegramState, "offset")).value == "43"
    polls = fake.of("getUpdates")
    assert "offset" not in polls[0] and polls[1]["offset"] == 43
    assert polls[0]["allowed_updates"] == ["message", "callback_query"]


async def test_dispatcher_sem_token_nao_inicia_e_loga_uma_vez(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "telegram_bot_token", SecretStr(""))
    worker = telegram_bot.TelegramDispatcher()
    with caplog.at_level(logging.INFO, logger=telegram_bot.logger.name):
        await worker.start()
        await worker.start()
    await worker.stop()
    assert worker.is_alive() is False and worker.bot is None
    assert [r.message for r in caplog.records].count("telegram_bot_disabled") == 1


async def test_dispatcher_com_token_inicia_e_para(monkeypatch, fake, session_factory):
    settings = get_settings()
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "telegram_allowed_chat_ids", str(CHAT))
    worker = telegram_bot.TelegramDispatcher()
    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: real_client(transport=httpx.MockTransport(fake.handler)))
    await worker.start()
    assert worker.is_alive() is True
    await worker.stop()
    assert worker.is_alive() is False


def test_logger_do_httpx_nao_vaza_o_token(caplog):
    logger = logging.getLogger("httpx")
    with caplog.at_level(logging.INFO, logger="httpx"):
        logger.info('HTTP Request: %s %s "%s"', "POST", f"https://api.telegram.org/bot{TOKEN}/getUpdates", "200 OK")
    assert TOKEN not in caplog.text
    assert "bot<redacted>" in caplog.text


# ------------------------------------------------------------------- timeouts do cliente


async def test_chamadas_sem_prazo_explicito_usam_o_timeout_do_cliente_e_getupdates_folga():
    seen: dict[str, dict] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path.rsplit("/", 1)[-1]] = dict(request.extensions["timeout"])
        return httpx.Response(200, json={"ok": True, "result": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=httpx.Timeout(30.0)) as http:
        client = telegram_bot.TelegramClient(TOKEN, http)
        await client.send_message(CHAT, "oi")
        await client.get_updates(None, 25)

    assert seen["sendMessage"]["read"] == 30.0  # nunca None (None = sem timeout no httpx)
    assert seen["getUpdates"]["read"] == 40.0  # > timeout do long polling


async def test_url_invalida_no_download_nao_vaza_o_token():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.InvalidURL(str(request.url))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = telegram_bot.TelegramClient(TOKEN, http)
        with pytest.raises(telegram_bot.TelegramError) as excinfo:
            await client.download("voice/a.oga")

    assert TOKEN not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
