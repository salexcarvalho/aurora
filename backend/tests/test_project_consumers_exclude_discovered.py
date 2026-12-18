"""AC21: projetos `descoberto` e `nao_encontrado` ficam fora dos consumidores curados (um teste por consumidor)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.models import Project, User
from app.services import aurora_endofday, briefing, morning_projects, squad_runtime, studio_launch
from app.services.project_visibility import is_curated

CURATED = "Curado"
HIDDEN = {"Descoberto", "Sumido"}


async def _seed(session_factory) -> None:
    async with session_factory() as s:
        s.add_all(
            [
                Project(id="c", name=CURATED, status="active", path="/p/curado", priority="high"),
                Project(id="d", name="Descoberto", status="descoberto", disk_status="ativo", path="/p/descoberto"),
                Project(id="s", name="Sumido", status="active", disk_status="nao_encontrado", path="/p/sumido"),
                Project(id="t", name="Sumido descoberto", status="descoberto", disk_status="nao_encontrado"),
            ]
        )
        await s.commit()


def test_is_curated_cobre_os_dois_eixos():
    assert is_curated(Project(name="a", status="active"))
    assert is_curated(Project(name="a", status="active", disk_status="ativo"))
    assert not is_curated(Project(name="a", status="descoberto"))
    assert not is_curated(Project(name="a", status="active", disk_status="nao_encontrado"))


async def test_briefing_nao_recebe_descobertos(session_factory):
    await _seed(session_factory)
    async with session_factory() as s:
        ctx = await briefing._gather_context(s, None)
    assert [p["name"] for p in ctx.projects] == [CURATED]


async def test_squads_nao_recebem_descobertos(session_factory):
    await _seed(session_factory)
    async with session_factory() as s:
        ctx = await squad_runtime._day_context(s)
    assert [p["name"] for p in ctx.projects] == [CURATED]


async def test_fim_do_dia_nao_consulta_git_de_descobertos(session_factory):
    await _seed(session_factory)
    asked: list[list[str]] = []

    async def collector(paths):
        asked.append(sorted(paths))
        return {}

    result = await aurora_endofday.collect_git(date(2026, 11, 18), session_factory, collector)
    assert asked == [["/p/curado"]] and result == {"commits": []}


async def test_briefing_da_manha_nao_lista_descobertos_nem_sumidos(session_factory, monkeypatch, tmp_path):
    await _seed(session_factory)
    async with session_factory() as s:
        s.add(Project(id="m", name="Mvp", status="mvp", path=str(tmp_path)))
        for project_id in ("c", "d", "s"):
            (await s.get(Project, project_id)).path = str(tmp_path)
        await s.commit()
    monkeypatch.setattr(morning_projects.reader, "git_summary", lambda _root: None)
    async with session_factory() as s:
        result = await morning_projects.top_projects(s, date(2026, 11, 18))
    assert result["total"] == 2
    assert sorted(p["name"] for p in result["top"]) == ["Curado", "Mvp"]


async def test_catalogo_do_estudio_esconde_descobertos_mas_mantem_o_projeto_da_sessao(session_factory, monkeypatch):
    await _seed(session_factory)
    approved = SimpleNamespace(
        sess=SimpleNamespace(id="sess", project_id="d"),
        rnd=SimpleNamespace(use_speckit=False, skill_meta={}),
        prompt_hash="hash",
    )

    async def fake_approved(*_args):
        return approved

    async def fake_goal(*_args):
        return "preciso mexer no Descoberto e no Curado"

    monkeypatch.setattr(studio_launch, "_approved", fake_approved)
    monkeypatch.setattr(studio_launch, "_goal_text", fake_goal)
    async with session_factory() as s:
        options = await studio_launch.launch_options(s, User(id="u", email="u@example.com", name="u"), "sess")
    assert [p.name for p in options.projects] == [CURATED]
    assert [p.name for p in options.suggested_projects] == [CURATED]
    assert options.project is not None and options.project.name == "Descoberto"
