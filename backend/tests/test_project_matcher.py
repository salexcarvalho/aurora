"""Resolvedor de nomes de projeto (AC18/AC19, Fase 4): corpus de fala (STT), camadas e prefixo de organização.

Funções puras: sem banco, rede nem LLM. Os nomes são fictícios, exceto os da spec (`ScoutManager`, `obraia`,
`StarLabs`, `infra`), e nenhum é de projeto restrito.
"""

from __future__ import annotations

import pytest

from app.services import project_matcher as pm
from app.services.project_matcher import Entry, match

CURATED = [
    "ScoutManager",
    "obraia",
    "StarLabs",
    "infra",
    "infravision",
    "aurora",
    "bussola",
    "planodefesacivil",
    "MapaViario",
    "scoutboard",
    "SmartMeter",
    "agentsia",
]
ORG_PREFIX = "orgx-mod"
ORG_SUFFIXES = [
    "faturamento",
    "estoque",
    "compras",
    "vendas",
    "frota",
    "contratos",
    "licitacoes",
    "patrimonio",
    "protocolo",
    "ouvidoria",
    "agenda",
    "relatorios",
    "auditoria",
    "cadastro",
    "financeiro",
    "folha",
    "almoxarifado",
    "convenios",
    "empenhos",
    "diarias",
    "viagens",
    "processos",
    "tarefas",
    "painel",
    "mapas",
    "sensores",
    "alertas",
    "chamados",
    "inventario",
    "manutencao",
    "obras",
    "saude",
    "escolas",
    "transporte",
    "habitacao",
    "tributos",
    "arrecadacao",
    "dividas",
    "orcamento",
    "metas",
    "indicadores",
    "pesquisa",
    "formularios",
    "documentos",
    "assinaturas",
    "notificacoes",
    "usuarios",
    "perfis",
    "acessos",
    "logs",
    "backup",
    "integracao",
    "gateway",
    "catalogo",
    "reservas",
    "ponto",
    "ferias",
    "treinamento",
    "recrutamento",
    "beneficios",
    "terceirizados",
    "fornecedores",
    "pagamentos",
    "cobranca",
    "fiscalizacao",
    "licenciamento",
]
EXAMPLELEGIS = ["examplelegis-api", "examplelegis-web", "examplelegis-docs", "examplelegis-mobile"]


def entries(names: list[str]) -> list[Entry]:
    return [Entry(name.lower(), (name.lower(), name)) for name in names]


CATALOG = entries(CURATED + EXAMPLELEGIS)
ORG = entries([f"{ORG_PREFIX}-{suffix}" for suffix in ORG_SUFFIXES])


def key(name: str) -> str:
    return name.lower()


def test_org_fixture_has_the_size_of_the_real_case():
    assert len(ORG_SUFFIXES) == len(set(ORG_SUFFIXES)) == 66


# ------------------------------------------------------------------ AC18: corpus de fala


@pytest.mark.parametrize(
    ("spoken", "target"),
    [
        ("SculptMainers", "ScoutManager"),
        ("sculpt mainers", "ScoutManager"),
        ("scout manager", "ScoutManager"),
        ("Scout-Manager", "ScoutManager"),
        ("o projeto scout manager", "ScoutManager"),
        ("obra i", "obraia"),
        ("obra ia", "obraia"),
        ("estar labs", "StarLabs"),
        ("star labs", "StarLabs"),
        ("start labs", "StarLabs"),
        ("bussola", "bussola"),
        ("bússola", "bussola"),
        ("agents ia", "agentsia"),
        ("mapa viario", "MapaViario"),
    ],
)
def test_spoken_names_resolve_to_the_project(spoken, target):
    found = match(spoken, CATALOG)
    assert (found.status, found.keys[:1]) == (pm.MATCH_RESOLVED, (key(target),))


def test_sculptmainers_is_fuzzy_with_the_phase_zero_margin():
    found = match("SculptMainers", CATALOG)
    assert found.layer == pm.LAYER_FUZZY
    assert pm.RESOLVE_SCORE <= found.score < 0.9


def test_exact_project_wins_over_a_longer_name_with_the_same_prefix():
    found = match("infra", CATALOG)
    assert (found.status, found.layer, found.keys) == (pm.MATCH_RESOLVED, pm.LAYER_EXACT, ("infra",))
    # sem o projeto exato, "infra" é só uma palavra solta: pergunta, não resolve
    without = match("infra", entries([name for name in CURATED if name != "infra"]))
    assert (without.status, without.keys) == (pm.MATCH_CONFIRM, ("infravision",))


def test_ambiguous_name_lists_up_to_three_options():
    found = match("examplelegis", CATALOG)
    assert found.status == pm.MATCH_AMBIGUOUS and found.layer == pm.LAYER_TOKENS
    assert len(found.keys) == pm.MAX_OPTIONS and set(found.keys) <= {key(n) for n in EXAMPLELEGIS}


def test_option_order_follows_the_order_of_the_entries():
    reordered = entries(list(reversed(EXAMPLELEGIS)))
    assert match("examplelegis", reordered).keys == tuple(key(n) for n in list(reversed(EXAMPLELEGIS))[:3])


@pytest.mark.parametrize("spoken", ["banana", "xylofone quantico", "zzzz", "casa do chuveiro", "   ", ""])
def test_unrelated_phrases_are_not_found(spoken):
    assert match(spoken, CATALOG).status == pm.MATCH_NONE


def test_empty_catalog_finds_nothing():
    assert match("scout manager", []).status == pm.MATCH_NONE


@pytest.mark.parametrize(("word", "target"), [("plano", "planodefesacivil"), ("mapa", "MapaViario"), ("scout", None)])
def test_single_generic_word_asks_and_never_resolves(word, target):
    found = match(word, CATALOG)
    assert found.layer == pm.LAYER_TOKENS and found.status in {pm.MATCH_CONFIRM, pm.MATCH_AMBIGUOUS}
    if target:
        assert found.keys == (key(target),)
    else:
        assert set(found.keys) == {"scoutmanager", "scoutboard"}


def test_close_competitors_ask_instead_of_resolving():
    near = entries(["scoutmanager", "scoutmanager2"])
    found = match("scout managr", near)
    assert found.status in {pm.MATCH_CONFIRM, pm.MATCH_AMBIGUOUS}
    assert found.keys[0] == "scoutmanager"


def test_low_score_band_asks_with_options():
    found = match("scoutmanagerzz extra longo", CATALOG)
    assert found.status in {pm.MATCH_NONE, pm.MATCH_CONFIRM}
    mid = pm.score("scoutmanager", "scoutmanxxxxx")
    assert pm.ASK_SCORE <= mid < pm.RESOLVE_SCORE


# ------------------------------------------------------------------ peças


def test_tokens_split_camel_case_separators_and_accents():
    assert pm.tokens("ScoutManager") == ("scout", "manager")
    assert pm.tokens("example-corp_Legis.api") == ("example", "corp", "legis", "api")
    assert pm.tokens("Bússola Ação") == ("bussola", "acao")
    assert pm.tokens("HTMLParser") == ("html", "parser")
    assert pm.compact("Scout Manager") == pm.compact("scout-manager") == "scoutmanager"


def test_query_tokens_drop_filler_words_but_keep_a_lone_filler():
    assert pm.query_tokens("o projeto scout manager") == ("scout", "manager")
    assert pm.query_tokens("projeto") == ("projeto",)


def test_phonetic_folds_common_stt_spellings():
    assert pm.phonetic("phone") == pm.phonetic("fone")
    assert pm.phonetic("kasa") == pm.phonetic("casa")
    assert pm.phonetic("mainers") == pm.phonetic("maners")
    assert pm.score("SculptMainers", "ScoutManager") > pm.score("SculptMainers", "scoutboard")


def test_common_tokens_flag_the_organization_prefix_only_in_large_catalogs():
    assert pm.common_tokens(ORG) == {"orgx", "mod"}
    assert pm.common_tokens(entries(["orgx-mod-a", "orgx-mod-b"])) == frozenset()


# ------------------------------------------------------------------ ~66 nomes com o mesmo prefixo (achado da Fase 0)


@pytest.mark.parametrize("suffix", ORG_SUFFIXES)
def test_full_name_with_prefix_is_exact(suffix):
    found = match(f"{ORG_PREFIX} {suffix}", ORG)
    assert (found.status, found.layer, found.keys) == (
        pm.MATCH_RESOLVED,
        pm.LAYER_EXACT,
        (key(f"{ORG_PREFIX}-{suffix}"),),
    )


@pytest.mark.parametrize("suffix", ORG_SUFFIXES)
def test_distinctive_word_alone_asks_for_that_project_only(suffix):
    found = match(suffix, ORG)
    assert found.keys[0] == key(f"{ORG_PREFIX}-{suffix}")
    assert found.status in {pm.MATCH_CONFIRM, pm.MATCH_AMBIGUOUS}  # palavra solta nunca resolve sozinha


@pytest.mark.parametrize("spoken", ["orgx", "orgx mod", "mod", "o projeto orgx mod"])
def test_the_prefix_alone_never_decides(spoken):
    found = match(spoken, ORG)
    assert found.status == pm.MATCH_AMBIGUOUS
    assert len(found.keys) == pm.MAX_OPTIONS


def test_prefix_plus_one_word_resolves_through_tokens():
    found = match("orgx faturamento", ORG)
    assert (found.status, found.keys) == (pm.MATCH_RESOLVED, ("orgx-mod-faturamento",))


def test_perturbed_names_never_resolve_to_the_wrong_project():
    """Erros de STT (letra a menos, trocada ou dobrada) nunca resolvem para outro projeto: ou acerta, ou pergunta."""
    wrong: list[tuple[str, str]] = []
    resolved = 0
    for suffix in ORG_SUFFIXES:
        target = key(f"{ORG_PREFIX}-{suffix}")
        middle = len(suffix) // 2
        variants = {
            suffix[:middle] + suffix[middle + 1 :],  # letra a menos
            suffix[:middle] + suffix[middle + 1] + suffix[middle] + suffix[middle + 2 :],  # letras trocadas
            suffix[:middle] + suffix[middle] + suffix[middle:],  # letra dobrada
        }
        for variant in variants:
            for spoken in (variant, f"{ORG_PREFIX} {variant}"):
                found = match(spoken, ORG)
                if found.status == pm.MATCH_RESOLVED:
                    resolved += 1
                    if found.keys != (target,):
                        wrong.append((spoken, found.keys[0]))
    assert wrong == []
    assert resolved > 100  # o teste não pode passar só porque nada resolve


def test_prefix_does_not_inflate_the_score_of_unrelated_names():
    """Sem o prefixo pesar, uma palavra sem relação não chega ao limiar de pergunta contra 66 nomes parecidos."""
    for spoken in ("banana", "zzz", f"{ORG_PREFIX} banana"):
        assert match(spoken, ORG).status in {pm.MATCH_NONE, pm.MATCH_AMBIGUOUS}
    assert match("banana", ORG).status == pm.MATCH_NONE


def test_exact_always_beats_fuzzy_property():
    for name in CURATED:
        found = match(name, CATALOG)
        assert (found.layer, found.keys) == (pm.LAYER_EXACT, (key(name),)), name
