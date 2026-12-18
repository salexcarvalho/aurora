"""Aurora L7 · sino: leitura tolerante do alerts.jsonl e marca de leitura por usuário."""

from __future__ import annotations

import json

import pytest

from app.services import aurora_alert_feed as feed
from app.services import aurora_alerts, auth


def _write(lines: list[str]) -> None:
    path = aurora_alerts.alerts_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _line(at: str, title: str, level: str = "info", **extra) -> str:
    return json.dumps({"at": at, "level": level, "title": title, "body": f"corpo {title}", **extra})


@pytest.fixture
def alerts_file():
    _write(
        [
            _line("2026-11-13T09:00:00-03:00", "A", "info"),
            "{json quebrado",
            _line("2026-11-13T11:00:00-03:00", "C", "urgente", source="aurora-backend"),
            json.dumps({"at": "2026-11-13T10:00:00-03:00"}),  # sem title
            json.dumps({"title": "sem at"}),
            json.dumps({"at": "ontem", "title": "at inválido"}),
            "[1, 2]",
            _line("2026-11-13T10:00:00-03:00", "B", "nivel-estranho"),
        ]
    )


async def test_parser_pula_linhas_invalidas_e_ordena(client, alerts_file):
    body = (await client.get("/api/aurora/alerts")).json()
    assert [i["title"] for i in body["items"]] == ["C", "B", "A"]
    assert body["total"] == 3 and body["unread_count"] == 3
    assert body["limit"] == 50 and body["offset"] == 0
    by_title = {i["title"]: i for i in body["items"]}
    assert by_title["B"]["level"] == "importante"  # level desconhecido normaliza como o emit
    assert by_title["A"]["source"] == "aurora" and by_title["C"]["source"] == "aurora-backend"
    assert set(by_title["A"]) == {"id", "at", "level", "title", "body", "source", "seen"}
    assert by_title["A"]["seen"] is False


def test_id_estavel_e_documentado():
    assert feed.alert_id("2026-11-13T09:00:00-03:00", "A") == feed.alert_id("2026-11-13T09:00:00-03:00", "A")
    assert len(feed.alert_id("x", "y")) == 16
    assert feed.alert_id("x", "y") != feed.alert_id("x", "z")


async def test_arquivo_ausente_retorna_vazio(client):
    body = (await client.get("/api/aurora/alerts")).json()
    assert body["items"] == [] and body["total"] == 0 and body["unread_count"] == 0


async def test_paginacao_e_since(client, alerts_file):
    page = (await client.get("/api/aurora/alerts?limit=1&offset=1")).json()
    assert [i["title"] for i in page["items"]] == ["B"] and page["total"] == 3
    since = (await client.get("/api/aurora/alerts", params={"since": "2026-11-13T10:00:00-03:00"})).json()
    assert [i["title"] for i in since["items"]] == ["C", "B"]
    assert (await client.get("/api/aurora/alerts?limit=0")).status_code == 422


async def test_marcar_como_visto_reduz_unread(client, alerts_file):
    response = await client.post("/api/aurora/alerts/seen", json={"until": "2026-11-13T10:00:00-03:00"})
    assert response.status_code == 200
    assert response.json()["unread_count"] == 1
    body = (await client.get("/api/aurora/alerts")).json()
    assert {i["title"]: i["seen"] for i in body["items"]} == {"C": False, "B": True, "A": True}
    assert body["unread_count"] == 1
    only_unread = (await client.get("/api/aurora/alerts?unread=true")).json()
    assert [i["title"] for i in only_unread["items"]] == ["C"] and only_unread["total"] == 1


async def test_seen_nunca_retrocede(client, alerts_file):
    await client.post("/api/aurora/alerts/seen", json={"until": "2026-11-13T11:00:00-03:00"})
    response = await client.post("/api/aurora/alerts/seen", json={"until": "2026-11-13T09:00:00-03:00"})
    assert response.json()["unread_count"] == 0
    assert response.json()["seen_until"].startswith("2026-11-13T14:00:00")  # 11:00-03:00 em UTC


async def test_seen_sem_corpo_marca_tudo(client, alerts_file):
    response = await client.post("/api/aurora/alerts/seen")
    assert response.status_code == 200 and response.json()["unread_count"] == 0


async def test_seen_e_por_usuario(client, alerts_file, session_factory):
    # a marca é gravada por usuário: o `seen` do dono não vale para outro id
    await client.post("/api/aurora/alerts/seen")
    async with session_factory() as session:
        other = await auth.create_owner(session, "outro@example.com", "strong-password", "Outro")
        assert await feed.get_seen_until(session, other.id) is None
    mine = (await client.get("/api/aurora/alerts")).json()
    assert mine["unread_count"] == 0


async def test_sino_exige_login(client, alerts_file):
    client.headers.pop("Authorization")
    assert (await client.get("/api/aurora/alerts")).status_code == 401
    assert (await client.post("/api/aurora/alerts/seen")).status_code == 401


async def test_nao_dono_nao_le_nem_marca_alertas(client, viewer_client, alerts_file):
    assert (await viewer_client.get("/api/aurora/alerts")).status_code == 403
    response = await viewer_client.post("/api/aurora/alerts/seen", json={})
    assert response.status_code == 403
    # o 403 não grava marca de leitura: o dono continua com tudo não lido
    assert (await client.get("/api/aurora/alerts")).json()["unread_count"] == 3


async def test_dono_le_e_marca_alertas(client, alerts_file):
    assert (await client.get("/api/aurora/alerts")).status_code == 200
    assert (await client.post("/api/aurora/alerts/seen", json={})).status_code == 200
