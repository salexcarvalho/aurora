"""Aurora F · heartbeat: regras de interrupção, dedupe, silêncio 22h–7h, agenda e /now."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services import agenda_view, aurora_alert_feed, aurora_alerts, signals
from app.services import aurora_heartbeat as hb

TZ = ZoneInfo("America/Sao_Paulo")


def at(hour: int, minute: int = 0, day: int = 14) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


class Recorder:
    """Emissor falso: guarda (level, title, body) e devolve uma entrada como `aurora_alerts.emit`."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def __call__(self, level: str, title: str, body: str) -> dict:
        self.calls.append((level, title, body))
        return {"at": at(12).isoformat(timespec="seconds"), "level": level, "title": title, "body": body}

    @property
    def titles(self) -> list[str]:
        return [c[1] for c in self.calls]


def sig(key="k1", severity="warning", title="Algo precisa de você", when=None, **over):
    raw = {
        "at": (when or at(9)).isoformat(),
        "source": "azure",
        "kind": "pr_review",
        "severity": severity,
        "title": title,
        "body": "detalhe",
        "dedupe_key": key,
        "data": {"url": "https://x.example/1"},
    }
    raw.update(over)
    return raw


def view_with(events: list[dict], day=None, now=None) -> dict:
    day = day or at(8).date()
    return agenda_view.build_day_view(agenda_view.normalize_events(events), day, now or at(8))


def ev(title, start, end, **over):
    return {"title": title, "start": start.isoformat(), "end": end.isoformat(), **over}


def cycle(tmp_path, now, rec, agenda=None):
    return hb.run_cycle(now, directory=tmp_path, agenda_loader=lambda _n: agenda, emitter=rec)


# ------------------------------------------------------------------ regras puras


@pytest.mark.parametrize(
    ("hour", "minute", "quiet"),
    [(6, 59, True), (7, 0, False), (12, 0, False), (21, 59, False), (22, 0, True), (23, 30, True), (0, 5, True)],
)
def test_silencio_22h_as_7h(hour, minute, quiet):
    assert hb.is_quiet(at(hour, minute)) is quiet


def test_silencio_usa_fuso_de_brasilia_mesmo_com_now_em_utc():
    assert hb.is_quiet(datetime(2026, 11, 15, 1, 0, tzinfo=timezone.utc)) is True  # 22:00 em Brasília
    assert hb.is_quiet(datetime(2026, 11, 14, 22, 0, tzinfo=timezone.utc)) is False  # 19:00 em Brasília


def _cand(severity):
    return hb.Candidate("k", "s", "k", severity, "t", "b", at(9).isoformat())


def test_regras_de_interrupcao():
    assert hb.decide(_cand("info"), at(10)) == hb.ACTION_DIGEST
    assert hb.decide(_cand("warning"), at(10)) == hb.ACTION_INTERRUPT
    assert hb.decide(_cand("critical"), at(10)) == hb.ACTION_INTERRUPT
    assert hb.decide(_cand("warning"), at(23)) == hb.ACTION_DEFER
    assert hb.decide(_cand("critical"), at(23)) == hb.ACTION_INTERRUPT
    assert hb.decide(_cand("info"), at(23)) == hb.ACTION_DIGEST


def test_severidade_vira_nivel_do_alerts_jsonl():
    assert [hb.alert_level(s) for s in ("info", "warning", "critical")] == ["info", "importante", "urgente"]
    assert set(hb.alert_level(s) for s in signals.SEVERITIES) <= set(aurora_alerts.LEVELS)


# ------------------------------------------------------------------ ciclo: sinais


def test_warning_interrompe_e_info_vira_resumo(tmp_path):
    signals.append_signal(sig("a", "warning", "Review pendente"), tmp_path)
    signals.append_signal(sig("b", "critical", "Produção caiu"), tmp_path)
    signals.append_signal(sig("c", "info", "Radar saiu"), tmp_path)
    rec = Recorder()
    result = cycle(tmp_path, at(10), rec)
    assert sorted(rec.calls) == [("importante", "Review pendente", "detalhe"), ("urgente", "Produção caiu", "detalhe")]
    assert result["emitted"] == 2 and result["digest"] == 1


def test_dedupe_nao_reemite_a_mesma_chave(tmp_path):
    signals.append_signal(sig("a"), tmp_path)
    rec = Recorder()
    cycle(tmp_path, at(10), rec)
    cycle(tmp_path, at(10, 5), rec)
    signals.append_signal(sig("a", title="mesmo assunto, texto novo"), tmp_path)  # mesma chave
    cycle(tmp_path, at(10, 10), rec)
    assert len(rec.calls) == 1
    signals.append_signal(sig("b"), tmp_path)
    cycle(tmp_path, at(10, 15), rec)
    assert len(rec.calls) == 2


def test_dedupe_expira_pelo_ttl(tmp_path):
    signals.append_signal(sig("a", when=at(10, 20)), tmp_path)
    rec = Recorder()
    ttl = timedelta(hours=1)
    hb.run_cycle(at(10), directory=tmp_path, agenda_loader=lambda _n: None, emitter=rec, ttl=ttl)
    hb.run_cycle(at(10, 30), directory=tmp_path, agenda_loader=lambda _n: None, emitter=rec, ttl=ttl)
    assert len(rec.calls) == 1
    hb.run_cycle(at(11, 30), directory=tmp_path, agenda_loader=lambda _n: None, emitter=rec, ttl=ttl)
    assert len(rec.calls) == 2  # a chave venceu e o sinal ainda está dentro da janela de leitura


def test_estado_persiste_entre_ciclos_em_arquivo(tmp_path):
    signals.append_signal(sig("a"), tmp_path)
    cycle(tmp_path, at(10), Recorder())
    state = json.loads((tmp_path / hb.STATE_FILENAME).read_text(encoding="utf-8"))
    assert "a" in state["seen"] and state["cursor"].startswith("2026-11-14T10:00")
    assert hb.load_state(tmp_path).cursor == at(10)
    # cursor/estado ilegível não derruba: volta ao padrão
    (tmp_path / hb.STATE_FILENAME).write_text("{quebrado", encoding="utf-8")
    assert hb.load_state(tmp_path).seen == {}


def test_silencio_so_critical_interrompe_e_o_resto_acumula(tmp_path):
    signals.append_signal(sig("w", "warning", "Review pendente", when=at(22, 30)), tmp_path)
    signals.append_signal(sig("c", "critical", "Produção caiu", when=at(22, 30)), tmp_path)
    rec = Recorder()
    result = cycle(tmp_path, at(23), rec)
    assert rec.titles == ["Produção caiu"] and result["deferred"] == 1
    cycle(tmp_path, at(23, 5), rec)  # nada novo, nada reemitido
    assert rec.titles == ["Produção caiu"]
    result = cycle(tmp_path, at(7, 0, day=15), rec)  # silêncio acabou: libera o acumulado
    assert rec.titles == ["Produção caiu", "Review pendente"]
    assert result["emitted"] == 1
    cycle(tmp_path, at(7, 5, day=15), rec)
    assert len(rec.calls) == 2


def test_muitos_acumulados_viram_um_unico_alerta(tmp_path):
    for i in range(5):
        signals.append_signal(sig(f"w{i}", "warning", f"Aviso {i}", when=at(22, 10 + i)), tmp_path)
    rec = Recorder()
    cycle(tmp_path, at(23), rec)
    assert rec.calls == []
    cycle(tmp_path, at(7, 0, day=15), rec)
    assert len(rec.calls) == 1 and rec.calls[0][0] == "importante"
    assert "5 avisos acumulados" in rec.calls[0][1]
    cycle(tmp_path, at(7, 5, day=15), rec)
    assert len(rec.calls) == 1


def test_info_nunca_interrompe_nem_de_dia_nem_de_noite(tmp_path):
    signals.append_signal(sig("i", "info"), tmp_path)
    rec = Recorder()
    cycle(tmp_path, at(10), rec)
    cycle(tmp_path, at(23), rec)
    assert rec.calls == []


def test_linhas_invalidas_nao_quebram_o_ciclo(tmp_path):
    (tmp_path / "azure.jsonl").write_text("{quebrado\n" + json.dumps(sig("ok")) + "\n[1]\n", encoding="utf-8")
    rec = Recorder()
    result = cycle(tmp_path, at(10), rec)
    assert result["skipped_lines"] == 2 and len(rec.calls) == 1


# ------------------------------------------------------------------ ciclo: agenda


def test_reuniao_em_10_minutos_avisa_uma_vez(tmp_path):
    now = at(14, 52)
    view = view_with([ev("Planning", at(15), at(16))], now=now)
    rec = Recorder()
    cycle(tmp_path, now, rec, view)
    cycle(tmp_path, at(14, 57), rec, view)
    assert len(rec.calls) == 1
    level, title, body = rec.calls[0]
    assert level == "importante" and title == "Reunião em 8 min: Planning" and "15:00" in body


def test_reuniao_longe_ou_ja_iniciada_nao_avisa(tmp_path):
    view = view_with(
        [ev("Longe", at(16), at(17)), ev("Passada", at(13), at(14)), ev("Dia todo", at(0), at(23), all_day=True)]
    )
    rec = Recorder()
    cycle(tmp_path, at(14, 30), rec, view)
    cycle(tmp_path, at(15, 5), rec, view)  # "Longe" ainda a 55 min
    assert rec.calls == []


def test_conflito_novo_avisa_uma_vez_e_ignora_conflito_passado(tmp_path):
    now = at(9)
    view = view_with([ev("A", at(10), at(11)), ev("B", at(10, 30), at(11, 30))], now=now)
    rec = Recorder()
    cycle(tmp_path, now, rec, view)
    cycle(tmp_path, at(9, 5), rec, view)
    assert rec.titles == ["Conflito de agenda: A x B"]
    # um conflito diferente aparece depois: é novo
    view2 = view_with([ev("A", at(10), at(11)), ev("B", at(10, 30), at(11, 30)), ev("C", at(10, 45), at(12))])
    cycle(tmp_path, at(9, 10), rec, view2)
    assert len(rec.calls) == 3  # A x C e B x C
    rec2 = Recorder()
    cycle(tmp_path / "outro", at(13), rec2, view)  # tudo já terminou: não é acionável
    assert rec2.calls == []


def test_agenda_indisponivel_nao_derruba_o_ciclo(tmp_path):
    signals.append_signal(sig("a"), tmp_path)

    def boom(_now):
        raise RuntimeError("agenda quebrou")

    rec = Recorder()
    hb.run_cycle(at(10), directory=tmp_path, agenda_loader=boom, emitter=rec)
    assert len(rec.calls) == 1


def test_emissao_real_grava_no_alerts_jsonl_com_nivel_correto(tmp_path):
    signals.append_signal(sig("a", "critical", "Produção caiu"), tmp_path)
    hb.run_cycle(at(10), directory=tmp_path, agenda_loader=lambda _n: None)
    lines = [json.loads(ln) for ln in aurora_alerts.alerts_file().read_text(encoding="utf-8").splitlines()]
    assert [(ln["level"], ln["title"]) for ln in lines] == [("urgente", "Produção caiu")]


# ------------------------------------------------------------------ /now


async def test_build_now_formato_ordem_e_limite(tmp_path):
    now = at(14, 55)
    for i in range(4):
        signals.append_signal(sig(f"w{i}", "warning", f"Aviso {i}", when=at(14, 10 + i)), tmp_path)
    signals.append_signal(sig("c", "critical", "Produção caiu", when=at(13)), tmp_path)
    signals.append_signal(sig("i", "info", "Radar saiu", when=at(14, 50)), tmp_path)
    view = view_with([ev("Planning", at(15), at(16))], now=now)
    body = await hb.build_now(now, directory=tmp_path, agenda_loader=lambda _n: view)
    assert set(body) == {"generated_at", "quiet_hours", "items"} and body["quiet_hours"] is False
    items = body["items"]
    assert len(items) == 5
    assert items[0]["title"] == "Produção caiu" and items[0]["severity"] == "critical"
    assert [i["severity"] for i in items] == ["critical"] + ["warning"] * 4  # info fica de fora do top 5
    assert items[1]["title"] == "Reunião às 15:00: Planning"  # warning mais recente (a 5 min)
    for item in items:
        assert set(item) == {"id", "source", "kind", "severity", "title", "body", "at", "action_url"}
        assert item["severity"] in signals.SEVERITIES
    assert items[0]["action_url"] == "https://x.example/1"


async def test_build_now_quiet_hours_e_url_insegura(tmp_path):
    signals.append_signal(sig("a", data={"url": "javascript:alert(1)"}, when=at(22, 30)), tmp_path)
    body = await hb.build_now(at(23), directory=tmp_path, agenda_loader=lambda _n: None)
    assert body["quiet_hours"] is True and body["items"][0]["action_url"] is None


async def test_build_now_inclui_alertas_mas_nao_os_que_o_heartbeat_emitiu(tmp_path):
    signals.append_signal(sig("a", "warning", "Review pendente", when=at(9)), tmp_path)
    cycle(tmp_path, at(10), Recorder())  # emite via emitter falso: só registra o estado
    state = hb.load_state(tmp_path)
    assert len(state.emitted) == 1
    aurora_alerts.emit("urgente", "Aurora · site fora do ar", "uptime")
    now = datetime.now(TZ)
    sent = aurora_alert_feed.alert_id(at(12).isoformat(timespec="seconds"), "Review pendente")
    assert sent in state.emitted
    body = await hb.build_now(now, directory=tmp_path, agenda_loader=lambda _n: None)
    titles = [i["title"] for i in body["items"]]
    assert "Aurora · site fora do ar" in titles
    alert = next(i for i in body["items"] if i["title"].startswith("Aurora ·"))
    assert alert["severity"] == "critical" and alert["kind"] == "alerta"


async def test_build_now_vazio(tmp_path):
    body = await hb.build_now(at(10), directory=tmp_path, agenda_loader=lambda _n: None)
    assert body["items"] == []
