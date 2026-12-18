"""Aurora F · GET /api/aurora/signals e /api/aurora/now: permissão, dono e contrato do /now."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.services import signals

NOW_KEYS = {"generated_at", "quiet_hours", "items"}
ITEM_KEYS = {"id", "source", "kind", "severity", "title", "body", "at", "action_url"}


@pytest.fixture
def sig_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "signals_dir", str(tmp_path / "signals"))
    agenda = tmp_path / "agenda"
    agenda.mkdir()
    monkeypatch.setattr(get_settings(), "agenda_dir", str(agenda))
    return tmp_path / "signals"


def put(sig_dir, key, severity="warning", minutes_ago=5, **over):
    raw = {
        "at": (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).astimezone().isoformat(),
        "source": "azure",
        "kind": "pr_review",
        "severity": severity,
        "title": f"Sinal {key}",
        "body": "detalhe",
        "dedupe_key": key,
        "data": {"url": "https://x.example/1"},
    }
    raw.update(over)
    signals.append_signal(raw, sig_dir)


async def test_now_formato_fixo(client, sig_dir):
    put(sig_dir, "a", "info", minutes_ago=1)
    put(sig_dir, "b", "critical", minutes_ago=30)
    put(sig_dir, "c", "warning", minutes_ago=2)
    response = await client.get("/api/aurora/now")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == NOW_KEYS and isinstance(body["quiet_hours"], bool)
    datetime.fromisoformat(body["generated_at"])
    assert [i["severity"] for i in body["items"]] == ["critical", "warning", "info"]
    for item in body["items"]:
        assert set(item) == ITEM_KEYS
        datetime.fromisoformat(item["at"])
    assert body["items"][0]["title"] == "Sinal b" and body["items"][0]["action_url"] == "https://x.example/1"


async def test_now_vazio_e_limite_de_5(client, sig_dir):
    assert (await client.get("/api/aurora/now")).json()["items"] == []
    for i in range(8):
        put(sig_dir, f"k{i}", "warning", minutes_ago=i + 1)
    assert len((await client.get("/api/aurora/now")).json()["items"]) == 5


async def test_signals_lista_filtra_since_e_limita(client, sig_dir):
    put(sig_dir, "velho", minutes_ago=120)
    put(sig_dir, "novo1", minutes_ago=10)
    put(sig_dir, "novo2", minutes_ago=5)
    (sig_dir / "azure.jsonl").write_text((sig_dir / "azure.jsonl").read_text() + "{quebrado\n", encoding="utf-8")
    body = (await client.get("/api/aurora/signals")).json()
    assert [i["dedupe_key"] for i in body["items"]] == ["novo2", "novo1", "velho"]
    assert body["total"] == 3 and body["skipped_lines"] == 1
    since = (datetime.now(timezone.utc) - timedelta(minutes=60)).isoformat()
    recent = (await client.get("/api/aurora/signals", params={"since": since})).json()
    assert [i["dedupe_key"] for i in recent["items"]] == ["novo2", "novo1"]
    assert len((await client.get("/api/aurora/signals?limit=1")).json()["items"]) == 1
    assert (await client.get("/api/aurora/signals?limit=0")).status_code == 422
    assert (await client.get("/api/aurora/signals?since=ontem")).status_code == 422


async def test_exige_login(client, sig_dir):
    client.headers.pop("Authorization")
    assert (await client.get("/api/aurora/now")).status_code == 401
    assert (await client.get("/api/aurora/signals")).status_code == 401


async def test_nao_dono_recebe_403(client, viewer_client, sig_dir):
    put(sig_dir, "a")
    assert (await viewer_client.get("/api/aurora/now")).status_code == 403
    assert (await viewer_client.get("/api/aurora/signals")).status_code == 403
    assert (await client.get("/api/aurora/now")).status_code == 200  # o dono continua lendo
