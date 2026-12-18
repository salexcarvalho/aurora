"""Fala do Bom dia para métricas: no máximo 2 números, vendas primeiro, BRL em pt-BR, dado velho fica mudo."""

from __future__ import annotations

import pytest

from app.services import morning_speech as speech


def _m(key: str, value: float, unit: str = "count", delta: float | None = None, label: str | None = None) -> dict:
    return {"key": key, "label": label or key.replace("_", " "), "value": value, "unit": unit, "delta_pct": delta}


def _source(name: str, *metrics: dict, stale: bool = False, error: str | None = None) -> dict:
    return {
        "id": name.lower(),
        "name": name,
        "as_of": "2026-11-15T21:00:00-03:00",
        "stale": stale,
        "metrics": list(metrics),
        "warnings": [],
        "error": error,
    }


def _business(*sources: dict) -> dict:
    return {"available": True, "sources": list(sources)}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "R$ 0,00"),
        (5, "R$ 5,00"),
        (1234.5, "R$ 1.234,50"),
        (1234567.891, "R$ 1.234.567,89"),
        (-80.1, "-R$ 80,10"),
    ],
)
def test_format_brl_pt_br(value, expected):
    assert speech.format_brl(value) == expected


def test_vendas_primeiro_e_depois_a_maior_variacao():
    business = _business(
        _source(
            "Magnetus",
            _m("assinaturas_novas", 3, delta=50.0, label="novas assinaturas"),
            _m("leads_novos", 8, delta=-80.0, label="novos leads"),
            _m("vendas_valor", 1234.5, "BRL", delta=1.0, label="vendas"),
            _m("mrr", 900, "BRL", delta=5.0, label="MRR"),
        )
    )

    picked = [m["key"] for _, m in speech.pick_business(business)]

    assert picked == ["vendas_valor", "leads_novos"]  # |-80| > |50|
    assert speech.business_line(business) == "Ontem, Magnetus: vendas: R$ 1.234,50 e novos leads: 8."


def test_sem_vendas_pega_as_duas_maiores_variacoes_e_nunca_passa_de_2():
    business = _business(
        _source("A", _m("x", 1, delta=5.0), _m("y", 2, delta=-30.0), _m("z", 3, delta=20.0)),
        _source("B", _m("w", 4, delta=25.0)),
    )

    assert [m["key"] for _, m in speech.pick_business(business)] == ["y", "w"]
    assert speech.business_line(business) == "Ontem, A: y: 2. Ontem, B: w: 4."


def test_vendas_zero_nao_tem_prioridade_e_metricas_zeradas_sem_delta_ficam_de_fora():
    business = _business(_source("A", _m("vendas_valor", 0, "BRL", delta=None), _m("cancelamentos", 0), _m("q", 2)))

    assert [m["key"] for _, m in speech.pick_business(business)] == ["q"]


def test_sem_delta_desempata_pelo_maior_valor():
    business = _business(_source("A", _m("a", 2), _m("b", 9), _m("c", 5)))

    assert [m["key"] for _, m in speech.pick_business(business)] == ["b", "c"]


def test_fonte_velha_com_erro_ou_vazia_nao_fala_e_secao_indisponivel_tambem_nao():
    business = _business(
        _source("Velha", _m("vendas_valor", 10, "BRL"), stale=True),
        _source("Quebrada", error="A fonte respondeu HTTP 500"),
        _source("Vazia"),
    )

    assert speech.pick_business(business) == [] and speech.business_line(business) is None
    assert speech.business_line({"available": False}) is None
    assert speech.business_line({"available": True, "reason": "not_configured", "sources": []}) is None
    assert speech.business_line({}) is None


def test_fonte_boa_fala_mesmo_com_outra_velha():
    business = _business(
        _source("Velha", _m("vendas_valor", 10, "BRL"), stale=True), _source("Boa", _m("q", 4, delta=1))
    )

    assert speech.business_line(business) == "Ontem, Boa: q: 4."


def test_valores_decimais_usam_virgula_e_entra_no_texto_final_antes_do_projeto():
    business = _business(_source("A", _m("taxa", 2.5, delta=3.0, label="taxa")))
    sections = {"business": business, "projects": {"available": True, "top": [{"name": "Zeta", "suggestion": "faça"}]}}

    text = speech.build_speech(greeting="Bom dia", name="Ana", sections=sections, tomorrow=False, afternoon=False)

    assert "Ontem, A: taxa: 2,5." in text
    assert text.index("Ontem, A") < text.index("Sobre Zeta")
