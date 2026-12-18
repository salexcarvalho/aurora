"""Resolvedor determinístico dos agentes locais (AC2): fala -> agente/verbo/params, sem LLM, em < 50 ms."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

import pytest

from app.host_local.manifest import get_manifest
from app.services import llm
from app.services import local_agent_resolver as resolver

PROJECT_ID = "b" * 24


async def _found(name: str) -> resolver.ProjectMatch:
    return resolver.ProjectMatch("found", project_id=PROJECT_ID, name=name)


async def _resolve(text: str, lookup=_found):
    return await resolver.resolve(text, get_manifest(), lookup)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "agent", "verb", "params"),
    [
        ("abre o Chrome", "chrome", "app.open", {}),
        ("Abra o Chrome.", "chrome", "app.open", {}),
        ("por favor abre o navegador", "chrome", "app.open", {}),
        ("abre o spotify", "system", "app.open", {"app": "spotify"}),
        ("abre a calculadora", "system", "app.open", {"app": "calculadora"}),
        ("fecha o Spotify", "system", "app.close", {"app": "spotify"}),
        ("lê a tela", "system", "screen.read", {}),
        ("abre a pasta do aurora", "system", "folder.open", {"project_id": PROJECT_ID}),
        ("abre o VS Code no aurora", "vscode", "project.open", {"project_id": PROJECT_ID}),
        ("abre o aurora no vscode", "vscode", "project.open", {"project_id": PROJECT_ID}),
        ("abre o teams", "teams", "app.open", {}),
        ("Aurora, abre o projeto Aurora no VS Code", "vscode", "project.open", {"project_id": PROJECT_ID}),
        (
            "abre o arquivo README.md do projeto aurora",
            "vscode",
            "file.open",
            {"project_id": PROJECT_ID, "file": "readme.md"},
        ),
        ("abre o orca", "orca", "app.open", {}),
        ("abre o aurora no orca", "orca", "project.open", {"project_id": PROJECT_ID}),
        ("abre o projeto aurora no orca", "orca", "project.open", {"project_id": PROJECT_ID}),
        ("quais as worktrees do aurora", "orca", "worktree.list", {"project_id": PROJECT_ID}),
        ("o que está rodando no orca", "orca", "sessions.status", {}),
    ],
)
async def test_known_phrases_resolve_without_llm(text, agent, verb, params):
    with patch.object(llm, "converse", new=AsyncMock(side_effect=AssertionError("LLM chamado"))) as converse:
        outcome = await _resolve(text)
    assert isinstance(outcome, resolver.Resolved)
    assert (outcome.agent, outcome.verb, outcome.params) == (agent, verb, params)
    converse.assert_not_called()


@pytest.mark.asyncio
async def test_url_keeps_original_case_and_query():
    url = "https://Example.com/Path?Token=abc"
    outcome = await _resolve(f"abre o link {url}")
    assert isinstance(outcome, resolver.Resolved)
    assert (outcome.agent, outcome.verb, outcome.params) == ("chrome", "url.open", {"url": url})
    meeting = await _resolve("entra na reunião https://teams.microsoft.com/l/meetup-join/x")
    assert isinstance(meeting, resolver.Resolved) and meeting.verb == "meeting.join"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "bom dia",
        "o que tem na agenda hoje",
        "abre o excel",  # app fora da lista do manifesto: não adivinha
        "abre o chrome e revisa o PR",  # verbo de análise anula a ação direta (RF-06)
        "analisa o projeto aurora no vs code",
        "",
        "   ",
    ],
)
async def test_non_app_speech_is_not_handled(text):
    assert await _resolve(text) is None


@pytest.mark.asyncio
async def test_resolution_is_fast():
    started = time.perf_counter()
    for _ in range(20):
        await _resolve("abre o VS Code no aurora")
    assert (time.perf_counter() - started) / 20 < 0.05  # < 50 ms por resolução


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "options", "expected"),
    [
        ("not_found", [], "Não encontrei"),
        ("ambiguous", ["a/aurora", "b/aurora"], "mais de um"),
        ("unavailable", [], "Não consegui consultar"),
    ],
)
async def test_unresolved_project_asks_one_short_question(status, options, expected):
    async def lookup(name: str) -> resolver.ProjectMatch:
        return resolver.ProjectMatch(status, name=name, options=options)

    outcome = await _resolve("abre o aurora no vs code", lookup)
    assert isinstance(outcome, resolver.Clarify)
    assert expected in outcome.question and outcome.options == options


@pytest.mark.asyncio
async def test_spoken_word_projeto_is_dropped_when_the_full_name_is_not_found():
    asked: list[str] = []

    async def lookup(name: str) -> resolver.ProjectMatch:
        asked.append(name)
        return resolver.ProjectMatch("not_found", name=name) if name.startswith("projeto ") else await _found(name)

    outcome = await _resolve("abre a pasta do projeto aurora", lookup)
    assert isinstance(outcome, resolver.Resolved) and outcome.params == {"project_id": PROJECT_ID}
    assert asked == ["projeto aurora", "aurora"]


@pytest.mark.asyncio
async def test_restricted_project_is_refused_before_any_host_call():
    async def lookup(name: str) -> resolver.ProjectMatch:
        return resolver.ProjectMatch("restricted", name=name)

    outcome = await _resolve("abre a pasta do corp", lookup)
    assert isinstance(outcome, resolver.Refused) and "restrito" in outcome.reason


@pytest.mark.asyncio
async def test_two_agents_matching_is_ambiguous_not_guessed():
    manifest = get_manifest()
    chrome = manifest.agents["chrome"]
    clone = chrome.model_copy(update={"id": "chrome2"})
    merged = type(manifest)(agents={**manifest.agents, "chrome2": clone}, errors={})
    outcome = await resolver.resolve("abre o chrome", merged, _found)
    assert isinstance(outcome, resolver.Clarify) and len(outcome.options) == 2


@pytest.mark.asyncio
async def test_lookup_project_blocks_restricted_catalog_entry(monkeypatch):
    entry = resolver.project_aliases.CatalogEntry(id="Example", name="Example", aliases=["cliente"], risk="restricted")
    monkeypatch.setattr(resolver, "_catalog_entry", lambda name: entry)

    async def must_not_run():
        raise AssertionError("o host não pode ser consultado para projeto restrito")

    monkeypatch.setattr(resolver, "_host_projects", must_not_run)
    match = await resolver.lookup_project("cliente")
    assert match.status == "restricted"


@pytest.mark.asyncio
async def test_lookup_project_matches_alias_and_flags_ambiguity(monkeypatch):
    entry = resolver.project_aliases.CatalogEntry(id="aurora", name="Aurora", aliases=["jarvinho"])
    monkeypatch.setattr(resolver, "_catalog_entry", lambda name: entry)

    async def projects():
        return [{"id": PROJECT_ID, "name": "aurora", "relative_path": "aurora"}]

    monkeypatch.setattr(resolver, "_host_projects", projects)
    found = await resolver.lookup_project("jarvinho")
    assert (found.status, found.project_id) == ("found", PROJECT_ID)

    async def twins():
        return [
            {"id": "1" * 24, "name": "aurora", "relative_path": "a/aurora"},
            {"id": "2" * 24, "name": "aurora", "relative_path": "b/aurora"},
        ]

    monkeypatch.setattr(resolver, "_host_projects", twins)
    assert (await resolver.lookup_project("aurora")).status == "ambiguous"
    monkeypatch.setattr(resolver, "_host_projects", AsyncMock(return_value=None))
    assert (await resolver.lookup_project("aurora")).status == "unavailable"


@pytest.mark.asyncio
async def test_tool_args_bind_with_same_rules():
    manifest = get_manifest()
    spec = manifest.agents["system"]
    close = spec.capability("app.close")
    params, labels = await resolver.params_from_args(spec, close, {"app": "Spotify"}, _found)
    assert params == {"app": "spotify"} and labels == {}
    with pytest.raises(resolver.BindError):
        await resolver.params_from_args(spec, close, {"app": "explorer"}, _found)
    with pytest.raises(resolver.BindError, match="falta informar"):
        await resolver.params_from_args(spec, close, {}, _found)
    folder = spec.capability("folder.open")
    params, labels = await resolver.params_from_args(spec, folder, {"project": "aurora"}, _found)
    assert params == {"project_id": PROJECT_ID} and labels == {"project": "aurora"}
