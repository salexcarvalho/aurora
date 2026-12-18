"""Aurora F · resumo de fim de expediente (18:10, seg-sex)."""

from __future__ import annotations

import json
from datetime import date, datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from app.config import get_settings
from app.models import OrcaRun, Project
from app.services import aurora_alerts, llm, signals, uptime_check
from app.services import aurora_endofday as eod

TZ = ZoneInfo("America/Sao_Paulo")
FRIDAY = date(2026, 11, 13)
NOW = datetime(2026, 11, 13, 18, 15, tzinfo=TZ)


def at(hour, minute=0, day=13):
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


@pytest.fixture
def env(tmp_path, monkeypatch, session_factory):
    """Diretórios isolados e fontes externas neutras."""
    agenda = tmp_path / "agenda"
    agenda.mkdir()
    monkeypatch.setattr(get_settings(), "agenda_dir", str(agenda))
    monkeypatch.setattr(uptime_check, "load_targets", lambda: [])
    monkeypatch.setattr(llm, "anthropic_key_configured", AsyncMock(return_value=False))
    monkeypatch.setattr(llm, "converse", AsyncMock(side_effect=AssertionError("LLM não deve ser chamado")))
    return {"out": tmp_path / "briefings", "signals": tmp_path / "signals", "agenda": agenda}


async def seed(session_factory):
    async with session_factory() as s:
        s.add(Project(id="p1", name="Aurora", path="/repos/aurora"))
        s.add(Project(id="p2", name="StarLabs", path="/repos/starlabs"))
        for run in (
            OrcaRun(
                id="r1",
                plan_id="x",
                project_id="p1",
                branch="aurora/f",
                state="done",
                pr_url="https://github.com/o/r/pull/9",
                created_at=at(10),
                finished_at=at(11),
            ),
            OrcaRun(id="r2", plan_id="x", project_id="p2", branch="aurora/g", state="error", created_at=at(14)),
            OrcaRun(
                id="r3",
                plan_id="x",
                project_id="p1",
                branch="velho",
                state="done",
                created_at=at(10, day=10),
                finished_at=at(11, day=10),
            ),
        ):
            s.add(run)
        await s.commit()


async def fake_git(paths):
    commit_today = {"sha": "a", "subject": "feat: novidade", "date": at(15).isoformat()}
    commit_old = {"sha": "b", "subject": "velho", "date": at(15, day=10).isoformat()}
    return {
        "/repos/aurora": ({"last_commit": commit_today}, None),
        "/repos/starlabs": ({"last_commit": commit_old}, None),
    }


def write_alerts(entries: list[dict]) -> None:
    path = aurora_alerts.alerts_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def write_agenda(env, day: str, events: list[dict]):
    (env["agenda"] / f"{day}.json").write_text(json.dumps({"date": day, "events": events}), encoding="utf-8")


async def test_gera_markdown_com_todas_as_secoes(env, session_factory):
    await seed(session_factory)
    signals.append_signal(
        {
            "at": at(9).isoformat(),
            "source": "azure",
            "kind": "pr_review",
            "severity": "warning",
            "title": "PR #12 aguarda review",
            "dedupe_key": "azure:12",
        },
        env["signals"],
    )
    signals.append_signal(
        {
            "at": at(9).isoformat(),
            "source": "radar",
            "kind": "novidade",
            "severity": "info",
            "title": "Radar",
            "dedupe_key": "r",
        },
        env["signals"],
    )
    write_alerts(
        [
            {"at": at(11).isoformat(), "level": "urgente", "title": "Site X fora do ar", "body": "caiu"},
            {"at": at(12).isoformat(), "level": "info", "title": "Resumo do dia", "body": "não é incidente"},
            {"at": at(11, day=12).isoformat(), "level": "urgente", "title": "Incidente de ontem", "body": ""},
        ]
    )
    write_agenda(
        env,
        "2026-11-16",
        [{"title": "Planning", "start": "2026-11-16T09:30:00-03:00", "end": "2026-11-16T10:30:00-03:00"}],
    )

    path = await eod.generate(
        NOW, factory=session_factory, directory=env["out"], signals_directory=env["signals"], git_collector=fake_git
    )
    assert path == env["out"] / "2026-11-13-fim.md"
    text = path.read_text(encoding="utf-8")
    assert "# Fim do expediente — 2026-11-13" in text
    assert "Aurora: feat: novidade" in text and "velho" not in text.split("## Execuções")[0]
    assert "PR Aurora (aurora/f): https://github.com/o/r/pull/9" in text
    assert "StarLabs · aurora/g · error" in text and "aurora/f · done" in text
    assert "[urgente] Site X fora do ar" in text and "Resumo do dia" not in text and "de ontem" not in text
    assert "azure/pr_review: PR #12 aguarda review" in text and "Radar" not in text
    # sexta-feira: a agenda "de amanhã" é a de segunda-feira
    assert "Agenda de 2026-11-16: 1 reunião(ões), 0 conflito(s); primeira às 09:30 (Planning)" in text
    lines = aurora_alerts.alerts_file().read_text(encoding="utf-8").splitlines()
    last = json.loads(lines[-1])
    assert last["level"] == "info" and last["title"] == eod.ALERT_TITLE
    assert "1 commit(s), 1 PR(s), 1 incidente(s), 1 pendência(s)" in last["body"]


async def test_idempotente_nao_regera_nem_reemite(env, session_factory):
    kwargs = {
        "factory": session_factory,
        "directory": env["out"],
        "signals_directory": env["signals"],
        "git_collector": fake_git,
    }
    assert await eod.generate(NOW, **kwargs) is not None
    first = (env["out"] / "2026-11-13-fim.md").read_text(encoding="utf-8")
    before = aurora_alerts.alerts_file().read_text(encoding="utf-8")
    assert await eod.generate(NOW, **kwargs) is None
    assert await eod.generate_if_due(at(23), **kwargs) is None
    assert (env["out"] / "2026-11-13-fim.md").read_text(encoding="utf-8") == first
    assert aurora_alerts.alerts_file().read_text(encoding="utf-8") == before


async def test_so_dias_uteis_depois_das_18h10(env, session_factory):
    kwargs = {
        "factory": session_factory,
        "directory": env["out"],
        "signals_directory": env["signals"],
        "git_collector": fake_git,
    }
    assert await eod.generate_if_due(at(18, 9), **kwargs) is None
    assert await eod.generate_if_due(at(14, 0, day=14), **kwargs) is None  # sábado
    assert await eod.generate_if_due(at(19, 0, day=15), **kwargs) is None  # domingo
    assert not env["out"].exists()
    assert await eod.generate_if_due(at(18, 10), **kwargs) is not None
    assert eod.next_workday(date(2026, 11, 13)) == date(2026, 11, 16)
    assert eod.next_workday(date(2026, 11, 16)) == date(2026, 11, 17)


async def test_fonte_com_falha_vira_indisponivel_sem_derrubar(env, session_factory):
    async def boom(_paths):
        raise RuntimeError("host agent fora")

    path = await eod.generate(
        NOW, factory=session_factory, directory=env["out"], signals_directory=env["signals"], git_collector=boom
    )
    text = path.read_text(encoding="utf-8")
    assert eod.UNAVAILABLE_LINE in text and "Fontes indisponíveis: git" in text


async def test_paragrafo_do_llm_e_opcional(env, session_factory):
    async def paragrafo(summary):
        assert "commits hoje" in eod.facts_for_llm(summary)
        return "Dia produtivo."

    async def quebra(_summary):
        raise RuntimeError("LLM caiu")

    kwargs = {"factory": session_factory, "signals_directory": env["signals"], "git_collector": fake_git}
    with_llm = await eod.generate(NOW, directory=env["out"], paragraph_fn=paragrafo, **kwargs)
    assert "Dia produtivo." in with_llm.read_text(encoding="utf-8")
    sem_llm = await eod.generate(at(18, 20, day=12), directory=env["out"], paragraph_fn=quebra, **kwargs)
    assert sem_llm.is_file() and "Dia produtivo." not in sem_llm.read_text(encoding="utf-8")


async def test_paragrafo_padrao_sem_chave_nao_chama_llm(env):
    assert await eod.llm_paragraph(eod.DaySummary(day=FRIDAY)) is None


async def test_paragrafo_padrao_usa_modelo_fast_so_com_numeros(env, monkeypatch):
    monkeypatch.setattr(llm, "anthropic_key_configured", AsyncMock(return_value=True))
    convo = AsyncMock(return_value=type("R", (), {"text": " Resumo curto. "})())
    monkeypatch.setattr(llm, "converse", convo)
    summary = eod.DaySummary(
        day=FRIDAY, pending=[{"source": "azure", "kind": "pr_review", "title": "segredo-do-cliente"}]
    )
    assert await eod.llm_paragraph(summary) == "Resumo curto."
    kwargs = convo.call_args.kwargs
    assert kwargs["role"] == "fast" and "segredo-do-cliente" not in kwargs["user"]
    convo.side_effect = RuntimeError("boom")
    assert await eod.llm_paragraph(summary) is None


def test_render_dia_vazio():
    text = eod.render_markdown(eod.DaySummary(day=FRIDAY))
    assert text.count(eod.NONE_LINE) == 4
