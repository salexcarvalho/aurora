"""`lookup_project` pelo banco (Fase 4): camadas do matcher, restrição (D-04), sumiu do disco (AC19) e refresh-on-miss.

Sem host agent, rede nem LLM. Os projetos são fictícios; os "restritos" usam rótulos genéricos.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from app.host_local.manifest import get_manifest
from app.models import Project
from app.services import local_agent_resolver as resolver
from app.services import project_sync

HOST_ID = "a" * 24
SECRET_PATH = "/home/ninguem/Pessoal/ScoutManager"
LAST_SEEN = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)
FOLDER_OPEN = "abre a pasta do {}"


def host_id(char: str) -> str:
    return char * 24


def make(pid: str, name: str, *, char: str, group: str = "pessoal", risk: str = "normal", **extra) -> Project:
    fields = {
        "id": pid,
        "name": name,
        "project_group": group,
        "risk": risk,
        "path": f"/home/ninguem/{group}/{name}",
        "path_canonical": f"/home/ninguem/{group}/{name}",
        "host_project_id": host_id(char),
        "disk_status": "ativo",
        "discovered_source": "disco",
        "aliases": [name],
        "status": "descoberto",
    }
    fields.update(extra)
    return Project(**fields)


def catalog() -> list[Project]:
    return [
        make("scoutmanager", "ScoutManager", char="1", path=SECRET_PATH),
        make("obraia", "obraia", char="2"),
        make("starlabs", "StarLabs", char="3"),
        make("infra", "infra", char="4"),
        make("infravision", "infravision", char="5"),
        make("examplelegis-api", "examplelegis-api", char="6"),
        make("examplelegis-web", "examplelegis-web", char="7"),
        make("planodefesacivil", "planodefesacivil", char="8"),
        make("secreto-core", "secreto-core", char="9", group="corp", risk="restricted"),
        make("secreto-web", "secreto-web", char="a", group="corp", risk="restricted"),
        make("sumido", "sumido", char="b", disk_status="nao_encontrado", last_seen_at=LAST_SEEN),
        make("sem-host", "sem-host", char="c", host_project_id=None),
    ]


@pytest.fixture(autouse=True)
def no_refresh(monkeypatch):
    """Por padrão o refresh-on-miss não faz nada (sem host nem banco real); cada teste liga o que precisa."""
    refresh = AsyncMock(return_value=None)
    monkeypatch.setattr(project_sync, "refresh_on_miss", refresh)
    return refresh


@pytest.fixture(autouse=True)
def no_yaml(monkeypatch):
    monkeypatch.setattr(resolver, "_catalog_entry", lambda name: None)


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as s:
        s.add_all(catalog())
        await s.commit()
        yield s


async def look(session, name: str) -> resolver.ProjectMatch:
    return await resolver.lookup_project(name, session=session)


async def test_exact_name_returns_the_host_id_without_exposing_a_path(session):
    found = await look(session, "scout manager")
    assert (found.status, found.project_id, found.name, found.heard) == ("found", host_id("1"), "ScoutManager", None)
    assert SECRET_PATH not in repr(found) and "/home" not in repr(found)


async def test_stt_misspelling_resolves_and_keeps_what_was_heard(session):
    found = await look(session, "SculptMainers")
    assert (found.status, found.project_id, found.name, found.heard) == (
        "found",
        host_id("1"),
        "ScoutManager",
        "SculptMainers",
    )


@pytest.mark.parametrize(("spoken", "pid"), [("obra i", "2"), ("estar labs", "3"), ("infra", "4")])
async def test_spec_examples_resolve(session, spoken, pid):
    assert (await look(session, spoken)).project_id == host_id(pid)


async def test_exact_infra_does_not_open_infravision(session):
    assert (await look(session, "infra")).project_id == host_id("4")


async def test_ambiguous_name_lists_options_without_ids(session):
    found = await look(session, "examplelegis")
    assert found.status == "ambiguous" and found.project_id is None
    assert sorted(found.options) == ["examplelegis-api", "examplelegis-web"]


async def test_single_word_asks_instead_of_opening(session):
    found = await look(session, "plano")
    assert (found.status, found.options, found.project_id) == ("confirm", ["planodefesacivil"], None)


async def test_unrelated_phrase_is_not_found_and_tries_one_refresh(session, no_refresh):
    found = await look(session, "banana")
    assert (found.status, found.name) == ("not_found", "banana")
    no_refresh.assert_awaited_once()


async def test_found_project_never_triggers_a_refresh(session, no_refresh):
    await look(session, "starlabs")
    no_refresh.assert_not_awaited()


async def test_refresh_on_miss_finds_a_project_created_minutes_ago(session, session_factory, no_refresh):
    async def sync_found_something():
        async with session_factory() as other:
            other.add(make("novidade", "novidade", char="d"))
            await other.commit()
        return project_sync.SyncSummary(status=project_sync.STATUS_OK, novos=1)

    no_refresh.side_effect = sync_found_something
    found = await look(session, "novidade")
    assert (found.status, found.project_id) == ("found", host_id("d"))
    no_refresh.assert_awaited_once()


async def test_refresh_that_did_not_run_keeps_not_found(session, no_refresh):
    no_refresh.return_value = project_sync.SyncSummary(status=project_sync.STATUS_HOST_DOWN)
    assert (await look(session, "novidade")).status == "not_found"


# ------------------------------------------------------------------ D-04 (AC14): restrito


async def test_restricted_project_is_recognized_but_never_opened(session):
    found = await look(session, "secreto core")
    assert found.status == "restricted" and found.project_id is None and found.options == []


async def test_restricted_candidates_never_leak_names_in_options(session):
    found = await look(session, "secreto")
    assert found.status == "restricted" and found.options == [] and found.project_id is None


async def test_mixed_candidates_offer_only_the_open_ones(session):
    session.add_all([make("segredos-ok", "segredos-ok", char="e")])
    await session.commit()
    found = await look(session, "segredos")
    assert found.status in {"confirm", "ambiguous"}
    assert found.options == ["segredos-ok"] and all("secreto" not in option for option in found.options)


async def test_restricted_flag_comes_from_the_database_group_too(session):
    session.add(make("so-grupo", "so-grupo", char="f", group="corp"))
    await session.commit()
    assert (await look(session, "so grupo")).status == "restricted"


async def test_yaml_restriction_still_wins_before_the_database(session, monkeypatch):
    entry = resolver.project_aliases.CatalogEntry(id="infra", name="infra", risk="restricted")
    monkeypatch.setattr(resolver, "_catalog_entry", lambda name: entry)
    assert (await look(session, "infra")).status == "restricted"


# ------------------------------------------------------------------ AC19: sumiu do disco


async def test_missing_project_reports_the_last_seen_date_and_has_no_id(session):
    found = await look(session, "sumido")
    assert (found.status, found.project_id, found.since) == ("missing", None, "10/11/2026")


async def test_project_without_host_id_falls_back_to_the_host_list(session, monkeypatch):
    async def host():
        return [{"id": host_id("z"), "name": "sem-host", "relative_path": "sem-host"}]

    monkeypatch.setattr(resolver, "_host_projects", host)
    found = await look(session, "sem host")
    assert (found.status, found.project_id) == ("found", host_id("z"))


# ------------------------------------------------------------------ sem descoberta / banco indisponível


async def test_database_without_discovery_uses_the_host_list(session_factory, monkeypatch):
    async with session_factory() as s:
        s.add(Project(id="velho", name="velho", status="active"))
        await s.commit()

        async def host():
            return [{"id": host_id("y"), "name": "velho", "relative_path": "velho"}]

        monkeypatch.setattr(resolver, "_host_projects", host)
        found = await look(s, "velho")
    assert (found.status, found.project_id) == ("found", host_id("y"))


async def test_without_session_keeps_the_previous_host_behavior(monkeypatch):
    monkeypatch.setattr(resolver, "_host_projects", AsyncMock(return_value=None))
    assert (await resolver.lookup_project("qualquer")).status == "unavailable"


async def test_database_failure_falls_back_to_the_host_list(session, monkeypatch, caplog):
    from sqlalchemy.exc import OperationalError

    async def boom(*_a, **_k):
        raise OperationalError("select", {}, Exception("x"))

    monkeypatch.setattr(session, "execute", boom)
    monkeypatch.setattr(resolver, "_host_projects", AsyncMock(return_value=[]))
    with caplog.at_level(logging.WARNING):
        assert (await look(session, "ScoutManager")).status == "not_found"
    assert "ScoutManager" not in caplog.text


# ------------------------------------------------------------------ fala completa


async def test_spoken_command_resolves_through_the_database_and_announces_what_was_heard(session):
    outcome = await resolver.resolve("abre o projeto SculptMainers no vscode", get_manifest(), session=session)
    assert isinstance(outcome, resolver.Resolved)
    assert outcome.params == {"project_id": host_id("1")}
    assert outcome.labels == {"project": "ScoutManager (entendi 'sculptmainers')"}  # a fala chega normalizada


async def test_exact_spoken_name_has_no_heard_note(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("star labs"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Resolved) and outcome.labels == {"project": "StarLabs"}


async def test_medium_confidence_asks_do_you_mean(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("plano"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Clarify) and outcome.question == "Você quis dizer planodefesacivil?"


async def test_ambiguous_spoken_name_asks_which_one(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("examplelegis"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Clarify) and "Qual deles" in outcome.question
    assert sorted(outcome.options) == ["examplelegis-api", "examplelegis-web"]


async def test_spoken_restricted_project_is_refused_without_naming_it(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("secreto core"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Refused) and "restrito" in outcome.reason and "secreto" not in outcome.reason


async def test_spoken_missing_project_says_since_when_and_does_not_open(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("sumido"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Clarify)
    assert "não está mais no disco desde 10/11/2026" in outcome.question and "atualize" in outcome.question


async def test_not_found_suggests_updating_the_list(session):
    outcome = await resolver.resolve(FOLDER_OPEN.format("banana"), get_manifest(), session=session)
    assert isinstance(outcome, resolver.Clarify) and "atualizar a lista" in outcome.question


# ------------------------------------------------------------------ ferramenta `agente_local`


async def test_tool_args_bind_by_the_database_and_label_the_heard_name(session):
    spec = get_manifest().agents["system"]
    capability = spec.capability("folder.open")
    params, labels = await resolver.params_from_args(spec, capability, {"project": "SculptMainers"}, session=session)
    assert params == {"project_id": host_id("1")}
    assert labels == {"project": "ScoutManager (entendi 'SculptMainers')"}


@pytest.mark.parametrize(
    ("spoken", "expect"),
    [
        ("secreto core", "restrito"),
        ("plano", "confirm"),
        ("sumido", "Sumiu do disco desde 10/11/2026"),
        ("banana", "not_found"),
    ],
)
async def test_tool_args_refuse_unresolved_projects(session, spoken, expect):
    spec = get_manifest().agents["system"]
    with pytest.raises(resolver.BindError, match=expect):
        await resolver.params_from_args(spec, spec.capability("folder.open"), {"project": spoken}, session=session)


async def test_lookup_logs_nothing_with_names_or_paths(session, caplog):
    with caplog.at_level(logging.DEBUG, logger="app"):
        for spoken in ("SculptMainers", "secreto core", "sumido", "banana"):
            await look(session, spoken)
    assert "ScoutManager" not in caplog.text and SECRET_PATH not in caplog.text and "secreto" not in caplog.text
