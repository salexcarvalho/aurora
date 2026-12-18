"""Top 3 projetos em andamento: filtro de status, ordem e sugestão determinística."""

from __future__ import annotations

from datetime import date

from app.models import Project
from app.services import morning_projects

TODAY = date(2026, 11, 16)


def test_sugestao_deterministica_na_ordem_pendencia_mudancas_acao_cadastrada():
    git = {"branch": "main", "nao_commitados": 3}
    assert morning_projects.suggest("Fazer X (STATUS.md:9)", git, "Y") == "Avance em: Fazer X"
    assert morning_projects.suggest(None, git, "Y") == "Feche as 3 mudanças não commitadas na branch main"
    assert morning_projects.suggest(None, {"branch": "m", "nao_commitados": 0}, "Y") == "Retome: Y"
    assert morning_projects.suggest(None, None, None) == morning_projects.NO_NEXT_STEP
    assert len(morning_projects.suggest("z" * 500, None, None)) <= morning_projects.SUGGESTION_MAX


async def test_top3_filtra_status_ordena_por_atividade_recente_e_prioridade(session_factory, monkeypatch, tmp_path):
    commits = {
        "Antigo": "2026-08-01",
        "Recente baixa": "2026-11-15",
        "Recente alta": "2026-11-10",
        "Recente media": "2026-11-16",
        "Corp": "2026-11-14",
    }
    for name in commits:
        (tmp_path / name).mkdir()

    def fake_git(root):
        return {
            "branch": "main",
            "commits_recentes": [{"data": commits[root.name], "assunto": "x"}],
            "nao_commitados": 0,
        }

    monkeypatch.setattr(morning_projects.reader, "git_summary", fake_git)
    async with session_factory() as s:
        for name, priority, status, group in (
            ("Antigo", "high", "active", None),
            ("Recente baixa", "low", "mvp", None),
            ("Recente alta", "high", "active", None),
            ("Recente media", "medium", "active", None),
            ("Corp", "medium", "active", "corp"),
            ("Planejando", "high", "planning", None),
            ("Ideia", "high", "idea", None),
        ):
            s.add(Project(name=name, priority=priority, status=status, project_group=group, path=str(tmp_path / name)))
        await s.commit()

    async with session_factory() as s:
        result = await morning_projects.top_projects(s, TODAY)

    assert result["total"] == 5  # planning e idea ficam de fora
    assert [p["name"] for p in result["top"]] == ["Recente alta", "Recente media", "Corp"]
    corp = result["top"][2]
    assert corp["restricted"] is True and corp["last_activity"] == "2026-11-14"
    assert all(p["suggestion"] for p in result["top"])


async def test_projeto_sem_caminho_usa_a_proxima_acao_cadastrada(session_factory):
    async with session_factory() as s:
        s.add(Project(name="Sem repo", status="active", next_action="Escrever a spec"))
        await s.commit()
    async with session_factory() as s:
        result = await morning_projects.top_projects(s, TODAY)

    top = result["top"][0]
    assert top["last_activity"] is None and top["suggestion"] == "Retome: Escrever a spec"
    assert top["next_action"] == "Escrever a spec"
