"""Radar IA: leitura tolerante dos relatórios diários gravados por cron externo."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import radar_ia

FIXTURE = Path(__file__).parent / "fixtures" / "radar_ia" / "2026-11-13.json"


@pytest.fixture
def radar_dir(monkeypatch, tmp_path):
    root = tmp_path / "radar-ia"
    root.mkdir()
    monkeypatch.setattr(radar_ia.settings, "radar_ia_dir", str(root))
    return root


def _write(root: Path, name: str, payload: dict | str) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    (root / name).write_text(text, encoding="utf-8")


def _minimal(report_date: str, headline: str, items: int = 1) -> dict:
    return {
        "date": report_date,
        "headline": headline,
        "items": [{"rank": i + 1, "title": f"Item {i + 1}"} for i in range(items)],
    }


async def test_latest_returns_most_recent_valid_report(client, radar_dir):
    shutil.copy(FIXTURE, radar_dir / "2026-11-13.json")
    _write(radar_dir, "2026-11-12.json", _minimal("2026-11-12", "ontem"))
    (radar_dir / "2026-11-13.md").write_text("# legível", encoding="utf-8")

    response = await client.get("/api/radar-ia/latest")

    assert response.status_code == 200
    body = response.json()
    assert body["date"] == "2026-11-13"
    assert body["headline"].startswith("OpenAI")
    # Item sem título é descartado; os demais vêm ordenados por rank.
    assert [item["rank"] for item in body["items"]] == [1, 2]
    # Fonte com esquema não-http é removida antes de chegar ao frontend.
    assert [source["url"] for source in body["items"][0]["sources"]] == ["https://www.theverge.com/ai"]
    assert body["market_pulse"] == ["Startup X capta US$ 100 mi"]
    assert body["content_angle"] == "Post comparando os dois lançamentos"


async def test_latest_404_when_directory_is_empty(client, radar_dir):
    response = await client.get("/api/radar-ia/latest")
    assert response.status_code == 404


async def test_latest_404_when_directory_is_missing(client, monkeypatch, tmp_path):
    monkeypatch.setattr(radar_ia.settings, "radar_ia_dir", str(tmp_path / "nao-existe"))
    response = await client.get("/api/radar-ia/latest")
    assert response.status_code == 404


async def test_list_reports_sorted_desc_with_limit(client, radar_dir):
    for day, items in (("2026-11-10", 1), ("2026-11-12", 3), ("2026-11-11", 2)):
        _write(radar_dir, f"{day}.json", _minimal(day, f"headline {day}", items))
    _write(radar_dir, "notas.json", _minimal("2026-11-14", "nome fora do padrão"))

    response = await client.get("/api/radar-ia/reports")
    assert response.status_code == 200
    assert response.json() == [
        {"date": "2026-11-12", "headline": "headline 2026-11-12", "items_count": 3},
        {"date": "2026-11-11", "headline": "headline 2026-11-11", "items_count": 2},
        {"date": "2026-11-10", "headline": "headline 2026-11-10", "items_count": 1},
    ]

    limited = await client.get("/api/radar-ia/reports", params={"limit": 2})
    assert [entry["date"] for entry in limited.json()] == ["2026-11-12", "2026-11-11"]


async def test_invalid_file_is_ignored_without_500(client, radar_dir, caplog):
    _write(radar_dir, "2026-11-11.json", _minimal("2026-11-11", "válido"))
    _write(radar_dir, "2026-11-12.json", "{ isto não é json SEGREDO")
    _write(radar_dir, "2026-11-13.json", "[1, 2, 3]")

    latest = await client.get("/api/radar-ia/latest")
    listed = await client.get("/api/radar-ia/reports")
    direct = await client.get("/api/radar-ia/reports/2026-11-12")

    assert latest.status_code == 200
    assert latest.json()["date"] == "2026-11-11"
    assert [entry["date"] for entry in listed.json()] == ["2026-11-11"]
    assert direct.status_code == 404
    assert "ignorado" in caplog.text
    assert "SEGREDO" not in caplog.text


async def test_optional_fields_missing_are_tolerated(client, radar_dir):
    _write(radar_dir, "2026-11-13.json", {"items": [{"title": "Só título"}]})

    response = await client.get("/api/radar-ia/reports/2026-11-13")

    assert response.status_code == 200
    body = response.json()
    assert body["date"] == "2026-11-13"
    assert body["headline"] == ""
    assert body["watchlist"] == []
    assert body["content_angle"] is None
    assert body["items"][0]["sources"] == []


async def test_get_report_by_date_and_404(client, radar_dir):
    shutil.copy(FIXTURE, radar_dir / "2026-11-13.json")

    found = await client.get("/api/radar-ia/reports/2026-11-13")
    missing = await client.get("/api/radar-ia/reports/2026-11-01")

    assert found.status_code == 200
    assert found.json()["generated_at"] == "2026-11-13T07:15:00-03:00"
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/radar-ia/reports/..%2F..%2Fsecret",
        "/api/radar-ia/reports/..",
        "/api/radar-ia/reports/2026-11-13.json",
        "/api/radar-ia/reports/2026-13-45",
        "/api/radar-ia/reports/%2Fetc%2Fpasswd",
    ],
)
async def test_path_traversal_is_blocked(client, radar_dir, path):
    secret = radar_dir.parent / "secret.json"
    secret.write_text(json.dumps(_minimal("2026-11-13", "VAZOU")), encoding="utf-8")

    response = await client.get(path)

    assert response.status_code in {404, 422}
    assert "VAZOU" not in response.text


def test_service_rejects_traversal_dates(radar_dir):
    for value in ("../secret", "2026-11-13/../../x", "", "2026-02-30"):
        with pytest.raises(radar_ia.InvalidReportDate):
            radar_ia.get_report(value)


def test_service_skips_symlinked_reports(radar_dir, tmp_path):
    outside = tmp_path / "fora.json"
    outside.write_text(json.dumps(_minimal("2026-11-13", "fora")), encoding="utf-8")
    (radar_dir / "2026-11-13.json").symlink_to(outside)

    assert radar_ia.get_report("2026-11-13") is None
    assert radar_ia.latest_report() is None


@pytest.mark.parametrize(
    "path",
    ["/api/radar-ia/latest", "/api/radar-ia/reports", "/api/radar-ia/reports/2026-11-13"],
)
async def test_routes_require_authentication(client, radar_dir, path):
    shutil.copy(FIXTURE, radar_dir / "2026-11-13.json")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as anonymous:
        response = await anonymous.get(path)
    assert response.status_code == 401
