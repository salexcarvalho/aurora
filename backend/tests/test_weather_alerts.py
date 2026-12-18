"""Aurora L3 · parse/filtro/persistência dos alertas (INMET e IDAP), sem rede.

Fixtures em tests/fixtures/weather/ (baixadas de verdade em 2026-11-13 e recortadas):
- inmet_avisos_ativos.json: 4 avisos reais (`hoje`/`futuro`); `municipios`/`geocodes`/polígono
  foram encurtados. 28692 e 28698 citam São Paulo (3550308); 28693 e 28694 não.
- idap_cap.xml: Atom/CAP com exatamente 2 entries. A 197721/2026 era um alerta real de
  "Itaverava/MG"; para ter um caso do município o `areaDesc`, o polígono e o geocode IBGE
  foram trocados por São Paulo/SP (hoje nenhum alerta real do feed cita a cidade).
  A 197722/2026 é um alerta real do estado de SP, fora do município.
"""

from __future__ import annotations

import copy
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pytest
from defusedxml.common import DefusedXmlException
from sqlalchemy import func, select

from app.config import get_settings
from app.models import WeatherAlert
from app.services import aurora_alerts, weather_alerts

FIXTURES = Path(__file__).parent / "fixtures" / "weather"
NOW = datetime(2026, 11, 13, 7, 0, tzinfo=timezone.utc)  # 04:00 em Brasília: IDAP ainda válido


@pytest.fixture
def inmet_payload() -> dict:
    return json.loads((FIXTURES / "inmet_avisos_ativos.json").read_text(encoding="utf-8"))


def _alert(**overrides) -> weather_alerts.AlertData:
    base = {
        "source": "inmet",
        "external_id": "inmet:1",
        "event": "Tempestade",
        "severity": "Perigo",
        "color": "orange",
        "starts_at": NOW,
        "ends_at": datetime(2026, 11, 13, 23, 0, tzinfo=timezone.utc),
        "area": "São Paulo - SP",
        "description": "Chuva forte.",
    }
    base.update(overrides)
    return weather_alerts.AlertData(**base)


def _jsonl_lines() -> list[dict]:
    path = aurora_alerts.alerts_file()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_normalize_remove_acento_e_caixa():
    assert weather_alerts.normalize("  São  PAULO ") == "sao paulo"
    assert weather_alerts.normalize(None) == ""


# ------------------------------------------------------------------ INMET


@pytest.mark.parametrize(
    ("severity", "color"),
    [
        ("Perigo Potencial", "yellow"),
        ("Perigo", "orange"),
        ("Grande Perigo", "red"),
        ("PERIGO  POTENCIAL", "yellow"),
        ("algo novo", "gray"),
        (None, "gray"),
    ],
)
def test_inmet_color(severity, color):
    assert weather_alerts.inmet_color(severity) == color


def test_parse_inmet_filtra_municipio_em_hoje_e_futuro(inmet_payload):
    alerts = weather_alerts.parse_inmet(inmet_payload, get_settings(), NOW)
    assert [a.external_id for a in alerts] == ["inmet:28692", "inmet:28698"]
    hoje = alerts[0]
    assert (hoje.source, hoje.event, hoje.severity, hoje.color) == ("inmet", "Tempestade", "Perigo Potencial", "yellow")
    assert hoje.area == "São Paulo - SP"
    assert hoje.starts_at.isoformat() == "2026-11-13T09:08:00-03:00"
    assert hoje.ends_at.isoformat() == "2026-11-13T23:59:00-03:00"
    assert hoje.description and "Chuva entre 20 e 30 mm/h" in hoje.description
    assert hoje.instruction and "Defesa Civil" in hoje.instruction
    assert hoje.url == "https://alertas2.inmet.gov.br/"
    assert alerts[1].starts_at.date().isoformat() == "2026-11-15"  # veio de "futuro"


def test_parse_inmet_casa_por_nome_quando_geocode_ausente(inmet_payload):
    for bucket in inmet_payload.values():
        for aviso in bucket:
            aviso["geocodes"] = ""
    assert [a.external_id for a in weather_alerts.parse_inmet(inmet_payload, get_settings(), NOW)] == [
        "inmet:28692",
        "inmet:28698",
    ]


def test_parse_inmet_casa_por_geocode_quando_nome_ausente(inmet_payload):
    for bucket in inmet_payload.values():
        for aviso in bucket:
            aviso["municipios"] = ""
    assert len(weather_alerts.parse_inmet(inmet_payload, get_settings(), NOW)) == 2


def test_parse_inmet_outro_municipio_nao_casa(inmet_payload):
    other = get_settings().model_copy(update={"weather_city_name": "Taubaté", "weather_ibge": "3554102"})
    assert weather_alerts.parse_inmet(inmet_payload, other, NOW) == []


def test_parse_inmet_encerrado_termina_agora_e_payload_invalido(inmet_payload):
    inmet_payload["hoje"][0]["encerrado"] = True
    alerts = weather_alerts.parse_inmet(inmet_payload, get_settings(), NOW)
    assert alerts[0].ends_at == NOW
    assert weather_alerts.parse_inmet([], get_settings(), NOW) == []
    assert weather_alerts.parse_inmet({"hoje": None, "futuro": ["x"]}, get_settings(), NOW) == []


# ------------------------------------------------------------------ IDAP / CAP


@pytest.mark.parametrize(
    ("severity", "color"),
    [("Extreme", "red"), ("Severe", "orange"), ("Moderate", "yellow"), ("Minor", "gray"), (None, "gray")],
)
def test_cap_color(severity, color):
    assert weather_alerts.cap_color(severity) == color


def test_parse_idap_fixture_duas_entries_uma_do_municipio():
    total, alerts = weather_alerts.parse_idap_file(FIXTURES / "idap_cap.xml", get_settings())
    assert total == 2
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.external_id == "idap:197721/2026"
    assert (alert.source, alert.event, alert.severity, alert.color) == ("idap", "CHUVAS INTENSAS", "Severe", "orange")
    assert alert.area == "São Paulo/SP"
    assert alert.starts_at.isoformat() == "2026-11-13T03:26:37-03:00"
    assert alert.ends_at.isoformat() == "2026-11-13T05:25:00-03:00"
    assert alert.instruction and "procure abrigo" in alert.instruction
    assert alert.url == "https://www.gov.br/mdr/pt-br/assuntos/protecao-e-defesa-civil/saiba-como-agir"


def test_parse_idap_usa_iterparse_e_libera_a_arvore(monkeypatch):
    captured: list[ET.Element] = []
    real = weather_alerts.defused_et.iterparse

    def spy(source, events=None, **kwargs):
        for event, elem in real(source, events=events, **kwargs):
            if not captured:
                captured.append(elem)  # raiz <feed>
            yield event, elem

    monkeypatch.setattr(weather_alerts.defused_et, "iterparse", spy)
    total, alerts = weather_alerts.parse_idap_file(FIXTURES / "idap_cap.xml", get_settings())
    assert (total, len(alerts)) == (2, 1)
    assert len(list(captured[0])) == 0  # nenhum <entry> ficou pendurado na raiz


def test_parse_idap_arquivo_grande_sintetico(tmp_path):
    xml = (FIXTURES / "idap_cap.xml").read_text(encoding="utf-8")
    head, rest = xml.split("  <entry>", 1)
    entry = "  <entry>" + rest.split("</entry>", 1)[0] + "</entry>\n"
    big = tmp_path / "big.xml"
    big.write_text(
        head
        + entry.replace("197721/2026", "1/2026") * 1
        + "".join(
            entry.replace("197721/2026", f"{n}/2026")
            .replace("São Paulo/SP", f"Cidade{n}/SP")
            .replace("-23.50,-46.70 -23.50,-46.55 -23.65,-46.55 -23.65,-46.70", "-10,-60 -10,-59 -11,-59 -11,-60")
            .replace("<value>3550308</value>", "<value>1</value>")
            for n in range(2, 400)
        )
        + "</feed>\n",
        encoding="utf-8",
    )
    total, alerts = weather_alerts.parse_idap_file(big, get_settings())
    assert total == 399
    assert [a.external_id for a in alerts] == ["idap:1/2026"]


def _cap_xml(area_xml: str, *, status: str = "Actual", msg_type: str = "Alert", severity: str = "Extreme") -> str:
    return f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><content type="text/xml">
    <alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><identifier>X/1</identifier>
    <sent>2026-11-13T01:00:00-03:00</sent><status>{status}</status><msgType>{msg_type}</msgType>
    <info><event>VENDAVAL</event><severity>{severity}</severity><expires>2026-11-14T01:00:00-03:00</expires>
    <description>d</description>{area_xml}</info></alert></content></entry></feed>"""


def _parse_text(tmp_path, xml: str):
    path = tmp_path / "a.xml"
    path.write_text(xml, encoding="utf-8")
    return weather_alerts.parse_idap_file(path, get_settings())[1]


def test_idap_casa_por_geocode_ibge(tmp_path):
    area = (
        "<area><areaDesc>Região X</areaDesc><geocode><valueName>IBGE</valueName><value>3550308</value></geocode></area>"
    )
    alerts = _parse_text(tmp_path, _cap_xml(area))
    assert [(a.color, a.area) for a in alerts] == [("red", "Região X")]


def test_idap_casa_por_poligono_do_estado(tmp_path):
    inside = "<area><areaDesc>BOTUCATU/SP</areaDesc><polygon>-22,-47 -22,-45 -24,-45 -24,-47</polygon></area>"
    outside = "<area><areaDesc>BOTUCATU/SP</areaDesc><polygon>-22,-49 -22,-48 -24,-48 -24,-49</polygon></area>"
    assert len(_parse_text(tmp_path, _cap_xml(inside))) == 1
    assert _parse_text(tmp_path, _cap_xml(outside)) == []


def test_idap_areadesc_lista_e_uf_diferente(tmp_path):
    lista = "<area><areaDesc>Tefé/AM, São Paulo/SP</areaDesc></area>"
    outra_uf = "<area><areaDesc>São Paulo/RJ</areaDesc></area>"
    assert len(_parse_text(tmp_path, _cap_xml(lista))) == 1
    assert _parse_text(tmp_path, _cap_xml(outra_uf)) == []


def test_idap_ignora_cancel_e_teste(tmp_path):
    area = "<area><areaDesc>São Paulo/SP</areaDesc></area>"
    assert _parse_text(tmp_path, _cap_xml(area, msg_type="Cancel")) == []
    assert _parse_text(tmp_path, _cap_xml(area, status="Test")) == []


# ------------------------------------------------------------------ persistência


async def test_upsert_idempotente_preserva_first_seen(session_factory):
    first = NOW
    later = datetime(2026, 11, 13, 7, 10, tzinfo=timezone.utc)
    async with session_factory() as session:
        created = await weather_alerts.upsert_alerts(session, [_alert()], first)
        assert len(created) == 1
    async with session_factory() as session:
        created = await weather_alerts.upsert_alerts(session, [_alert(severity="Grande Perigo", color="red")], later)
        assert created == []
        rows = (await session.execute(select(WeatherAlert))).scalars().all()
        assert len(rows) == 1
        assert rows[0].color == "red"  # campos mutáveis atualizam
        assert rows[0].first_seen_at.replace(tzinfo=timezone.utc) == first  # só na inserção


async def test_jsonl_uma_unica_vez_so_para_laranja_e_vermelho(session_factory):
    alerts = [
        _alert(external_id="a", color="yellow", severity="Perigo Potencial"),
        _alert(external_id="b", color="orange", event="Tempestade"),
        _alert(external_id="c", color="red", severity="Grande Perigo", event="Vendaval"),
        _alert(external_id="d", color="gray"),
    ]
    async with session_factory() as session:
        assert await weather_alerts.persist_and_notify(session, alerts, NOW) == 4
    lines = _jsonl_lines()
    assert [(line["level"], line["title"]) for line in lines] == [
        ("importante", "Alerta laranja: Tempestade"),
        ("urgente", "Alerta vermelho: Vendaval"),
    ]
    assert {"at", "level", "title", "body"} <= set(lines[0])
    assert "São Paulo - SP" in lines[0]["body"]
    # segunda rodada com os mesmos alertas: nada novo, nenhuma linha nova
    async with session_factory() as session:
        assert await weather_alerts.persist_and_notify(session, alerts, NOW) == 0
    assert len(_jsonl_lines()) == 2


async def test_jsonl_nao_alerta_o_que_ja_expirou(session_factory):
    expired = _alert(ends_at=datetime(2026, 11, 13, 6, 0, tzinfo=timezone.utc))
    async with session_factory() as session:
        await weather_alerts.persist_and_notify(session, [expired], NOW)
    assert _jsonl_lines() == []


async def test_active_alerts_filtra_expirados_e_ordena_por_gravidade(session_factory):
    ends = datetime(2026, 11, 13, 23, 0, tzinfo=timezone.utc)
    alerts = [
        _alert(external_id="y", color="yellow", ends_at=ends),
        _alert(external_id="r", color="red", ends_at=ends),
        _alert(external_id="o", color="orange", ends_at=None),
        _alert(external_id="old", color="red", ends_at=datetime(2026, 11, 13, 6, 0, tzinfo=timezone.utc)),
    ]
    async with session_factory() as session:
        await weather_alerts.upsert_alerts(session, alerts, NOW)
        active = await weather_alerts.active_alerts(session, NOW)
        total = (await session.execute(select(func.count()).select_from(WeatherAlert))).scalar_one()
    assert total == 4
    assert [row.external_id for row in active] == ["r", "o", "y"]


def test_inmet_payload_nao_e_mutado(inmet_payload):
    snapshot = copy.deepcopy(inmet_payload)
    weather_alerts.parse_inmet(inmet_payload, get_settings(), NOW)
    assert inmet_payload == snapshot


# ------------------------------------------------------------------ XML hostil


BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>
<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>&b;</title></entry></feed>"""
XXE = """<?xml version="1.0"?>
<!DOCTYPE feed [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>&x;</title></entry></feed>"""
DTD_ONLY = """<?xml version="1.0"?><!DOCTYPE feed><feed xmlns="http://www.w3.org/2005/Atom"></feed>"""


@pytest.mark.parametrize("hostile", [BILLION_LAUGHS, XXE, DTD_ONLY], ids=["entity-expansion", "xxe", "dtd"])
def test_parse_idap_rejeita_dtd_e_entidades(tmp_path, hostile):
    path = tmp_path / "hostile.xml"
    path.write_text(hostile, encoding="utf-8")
    with pytest.raises(DefusedXmlException):
        weather_alerts.parse_idap_file(path, get_settings())
