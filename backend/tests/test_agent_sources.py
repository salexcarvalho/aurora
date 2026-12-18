"""Fontes reais dos especialistas: cada fetcher lê dados locais (fixtures/tmp/SQLite), sem docker nem rede."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.models import (
    AutomationExecution,
    InstagramAnalysisRun,
    InstagramResearchWorkspace,
    OrcaRun,
    PerformanceMetric,
    Project,
    Task,
    UptimeCheck,
    UserToolShortcut,
)
from app.services import agent_sources, agent_tools, auth, radar_ia, signals, uptime_check

NOW = datetime.now(timezone.utc)
CTX = SimpleNamespace(agenda="")


@pytest_asyncio.fixture
async def db(session_factory):
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def owner(db):
    return await auth.create_owner(db, "owner@example.com", "strong-password", "Owner")


# ------------------------------------------------------------------ mapa de ferramentas


def test_every_new_source_is_wired_to_its_agent():
    wired = {
        ("atlas", "task_tracking"): agent_sources.fetch_deadline_tasks,
        ("atlas", "agenda_overview"): agent_sources.fetch_agenda,
        ("orbita", "agenda_overview"): agent_sources.fetch_agenda,
        ("vigia", "trend_research"): agent_sources.fetch_radar_ia,
        ("eco", "social_planning"): agent_sources.fetch_instagram_analysis,
        ("engrenagem", "small_automation"): agent_sources.fetch_tool_shortcuts,
        ("engrenagem", "workflow_simplification"): agent_sources.fetch_automation_runs,
        ("alicerce", "infra_status"): agent_sources.fetch_service_health,
        ("alicerce", "failure_triage"): agent_sources.fetch_failure_triage,
        ("sonda", "latency_trace"): agent_sources.fetch_latency_trace,
        ("sentinela", "dependency_inventory"): agent_sources.fetch_dependency_inventory,
    }
    for (agent_id, tool_id), fetcher in wired.items():
        tools = {tool.id: tool for tool in agent_tools.tools_for_agent(agent_id)}
        assert tools[tool_id].fetch is fetcher, (agent_id, tool_id)


def test_bussola_keeps_blocked_tasks_and_captain_no_longer_duplicates_it():
    nick = {t.id: t for t in agent_tools.tools_for_agent("bussola")}
    captain = {t.id: t for t in agent_tools.tools_for_agent("atlas")}
    assert nick["project_oversight"].fetch is agent_tools._fetch_failed_tasks
    assert captain["task_tracking"].fetch is not agent_tools._fetch_failed_tasks


def test_no_tool_description_promises_docker_or_unavailable_data():
    for tools in agent_tools.AGENT_TOOL_MAP.values():
        for tool in tools:
            assert "distributed tracing" not in tool.description.lower()
            assert "container logs" not in tool.description.lower()


# ------------------------------------------------------------------ tarefas e agenda


async def test_deadline_tasks_flag_overdue_and_due_today(db):
    from app.services import agenda_view

    today = datetime.now(agenda_view.LOCAL_TZ).date()
    db.add_all(
        [
            Task(title="Atrasada", status="open", end_date=today - timedelta(days=2), priority="high"),
            Task(title="Hoje", status="open", end_date=today),
            Task(title="Futura", status="open", end_date=today + timedelta(days=5)),
            Task(title="Concluída", status="done", end_date=today),
            Task(title="Bloqueada", status="blocked", end_date=today),
        ]
    )
    await db.commit()

    text = await agent_sources.fetch_deadline_tasks(db, CTX)

    assert "ATRASADA há 2 dia(s)" in text
    assert "vence hoje" in text
    assert "vence em 5 dia(s)" in text
    assert text.index("Atrasada") < text.index("Hoje") < text.index("Futura")
    assert "Concluída" not in text
    assert "Bloqueada" not in text


async def test_deadline_tasks_empty_without_open_tasks(db):
    assert await agent_sources.fetch_deadline_tasks(db, CTX) == ""


async def test_agenda_fetch_requires_owner_gated_context(db):
    assert await agent_sources.fetch_agenda(db, SimpleNamespace(agenda="")) == ""
    assert await agent_sources.fetch_agenda(db, SimpleNamespace()) == ""


async def test_agenda_fetch_returns_detailed_digest(db, monkeypatch):
    monkeypatch.setattr(
        agent_sources.agenda_digest, "digest_text", lambda days, now, detailed=False: f"digest {days} {detailed}"
    )

    text = await agent_sources.fetch_agenda(db, SimpleNamespace(agenda="algo"))

    assert "Agenda interna" in text
    assert "digest 2 True" in text


# ------------------------------------------------------------------ pesquisa e social


@pytest.fixture
def radar_dir(monkeypatch, tmp_path):
    root = tmp_path / "radar-ia"
    root.mkdir()
    monkeypatch.setattr(radar_ia.settings, "radar_ia_dir", str(root))
    return root


async def test_radar_ia_summarizes_latest_report_as_untrusted(db, radar_dir):
    payload = {
        "headline": "Manchete do dia",
        "items": [{"rank": 1, "title": "Modelo novo", "summary": "Resumo", "impact": "alto", "category": "modelos"}],
        "watchlist": ["Observar preços"],
        "content_angle": "Ângulo X",
    }
    (radar_dir / "2026-11-13.json").write_text(json.dumps(payload), encoding="utf-8")

    text = await agent_sources.fetch_radar_ia(db, CTX)

    assert "Radar IA (2026-11-13)" in text
    assert "Manchete do dia" in text
    assert "[alto/modelos] Modelo novo" in text
    assert "Observar: Observar preços" in text
    assert "DADOS_NAO_CONFIAVEIS fonte=radar_ia" in text


async def test_radar_ia_empty_without_reports(db, radar_dir):
    assert await agent_sources.fetch_radar_ia(db, CTX) == ""


async def _workspace(db, owner):
    workspace = InstagramResearchWorkspace(user_id=owner.id, niche="ia", own_handle="eu")
    db.add(workspace)
    await db.flush()
    return workspace


async def test_instagram_analysis_reads_latest_run(db, owner):
    workspace = await _workspace(db, owner)
    report = {
        "meta": {"selected_posts": 12, "mature_posts": 9},
        "top_outliers": [{"handle": "rival", "format": "reel", "score": 3.2, "hook": "Pare de fazer isso"}],
        "themes": {"all": [{"theme": "agentes", "median_score": 1.8, "posts": 4}]},
        "ideas": [{"priority": 1, "theme": "agentes", "format": "carousel", "why": "mediana 1.8x"}],
        "alerts": [{"type": "low_confidence"}],
    }
    db.add(
        InstagramAnalysisRun(
            workspace_id=workspace.id, user_id=owner.id, period_end=NOW, post_count=12, report_json=report
        )
    )
    await db.commit()

    text = await agent_sources.fetch_instagram_analysis(db, CTX)

    assert "12 post(s) analisados (9 maduros)" in text
    assert "@rival (reel): score 3.2" in text
    assert "tema agentes" in text
    assert "ideia 1: agentes em carousel" in text
    assert "low_confidence" in text
    assert "DADOS_NAO_CONFIAVEIS fonte=instagram" in text


async def test_instagram_analysis_empty_without_runs(db):
    assert await agent_sources.fetch_instagram_analysis(db, CTX) == ""


# ------------------------------------------------------------------ automações


async def test_tool_shortcuts_hide_target(db, owner):
    db.add(
        UserToolShortcut(
            user_id=owner.id,
            name="Abrir painel",
            normalized_name="abrir painel",
            kind="url",
            target="https://segredo.example/token",
            risk="low",
        )
    )
    await db.commit()

    text = await agent_sources.fetch_tool_shortcuts(db, CTX)

    assert "Abrir painel (tipo=url, risco=low)" in text
    assert "segredo.example" not in text


async def test_automation_runs_group_by_tool_and_ignore_old_runs(db):
    def run(tool: str, status: str, days_ago: int = 0) -> AutomationExecution:
        return AutomationExecution(
            request_fingerprint="f" * 64,
            tool_id=tool,
            status=status,
            started_at=NOW - timedelta(days=days_ago),
        )

    db.add_all(
        [run("open_app", "succeeded"), run("open_app", "succeeded"), run("open_app", "failed"), run("old", "ok", 30)]
    )
    await db.commit()

    text = await agent_sources.fetch_automation_runs(db, CTX)

    assert "open_app: failed=1, succeeded=2" in text
    assert "old" not in text


async def test_automation_runs_empty_without_history(db):
    assert await agent_sources.fetch_automation_runs(db, CTX) == ""


# ------------------------------------------------------------------ infraestrutura


async def test_service_health_reads_uptime_checks(db, monkeypatch):
    target = uptime_check.Target(id="api", name="API local", url="http://localhost:8091/api/health", criticality="alta")
    monkeypatch.setattr(uptime_check, "load_targets", lambda path=None: [target])
    db.add(UptimeCheck(target_id="api", checked_at=NOW, ok=True, status_code=200, latency_ms=42))
    await db.commit()

    text = await agent_sources.fetch_service_health(db, CTX)

    assert "API local [alta]: up" in text
    assert "latência 42 ms" in text
    assert "uptime 24h 100.0%" in text


async def test_service_health_says_so_when_nothing_is_monitored(db, monkeypatch):
    monkeypatch.setattr(uptime_check, "load_targets", lambda path=None: [])

    text = await agent_sources.fetch_service_health(db, CTX)

    assert "Nenhum alvo de monitoramento configurado" in text


def _metric(**values) -> PerformanceMetric:
    base = {"metric_type": "llm", "name": "model-a", "duration_ms": 100, "status": "ok", "created_at": NOW}
    return PerformanceMetric(**{**base, **values})


async def test_failure_triage_groups_recent_failures(db):
    db.add_all(
        [
            _metric(status="error", metadata_json={"error_kind": "timeout"}),
            _metric(status="error", metadata_json={"error_kind": "timeout"}),
            _metric(metric_type="tool", name="agenda", status="error"),
            _metric(status="ok"),
            _metric(status="error", created_at=NOW - timedelta(days=3)),
        ]
    )
    await db.commit()

    text = await agent_sources.fetch_failure_triage(db, CTX)

    assert "llm:model-a: 2 falha(s), último tipo de erro timeout" in text
    assert "tool:agenda: 1 falha(s)" in text


async def test_failure_triage_reports_clean_window(db):
    db.add(_metric(status="ok"))
    await db.commit()

    assert "Nenhuma falha" in await agent_sources.fetch_failure_triage(db, CTX)


async def test_latency_trace_ranks_slowest_operations_first(db):
    db.add_all(
        [
            _metric(name="rapido", duration_ms=50),
            _metric(name="lento", duration_ms=9000),
            _metric(name="lento", duration_ms=7000),
            _metric(name="antigo", duration_ms=99999, created_at=NOW - timedelta(days=2)),
        ]
    )
    await db.commit()

    text = await agent_sources.fetch_latency_trace(db, CTX)

    assert text.index("llm:lento") < text.index("llm:rapido")
    assert "p95 9000 ms, máx 9000 ms, n=2" in text
    assert "antigo" not in text


async def test_latency_trace_empty_without_metrics(db):
    assert await agent_sources.fetch_latency_trace(db, CTX) == ""


# ------------------------------------------------------------------ dependências


async def test_dependency_inventory_lists_versions_and_disclaims_cve_lookup(db, monkeypatch, tmp_path):
    monkeypatch.setattr(agent_sources, "PROJECT_ROOT", tmp_path)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"dependencies": {"react": "^18.3.1"}}), encoding="utf-8"
    )

    text = await agent_sources.fetch_dependency_inventory(db, CTX)

    assert "Python instalado:" in text
    assert "fastapi==" in text
    assert "react@^18.3.1" in text
    assert "Sem consulta a base de CVE" in text


def test_requirement_name_skips_extras():
    assert agent_sources._requirement_name("fastapi>=0.110") == "fastapi"
    assert agent_sources._requirement_name('playwright; extra == "automation"') is None


def test_frontend_dependencies_ignores_missing_or_malformed_manifest(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_sources, "PROJECT_ROOT", tmp_path)
    assert agent_sources._frontend_dependencies() == []
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text("[]", encoding="utf-8")
    assert agent_sources._frontend_dependencies() == []


# ------------------------------------------------------------------ Cume: carreira e entregas


def test_cume_career_tools_are_wired_and_sales_is_gone():
    tools = {tool.id: tool for tool in agent_tools.tools_for_agent("cume")}

    assert set(tools) == {"weekly_deliveries", "review_pending", "project_milestones", "career_visibility"}
    assert tools["weekly_deliveries"].fetch is agent_sources.fetch_weekly_deliveries
    assert tools["review_pending"].fetch is agent_sources.fetch_review_pending
    assert tools["project_milestones"].fetch is agent_sources.fetch_project_milestones
    assert tools["career_visibility"].fetch is None
    assert agent_tools.capability_score("quanto vendi no funil de vendas", "cume") == 0
    assert agent_tools.capability_score("o que entreguei, para minha carreira", "cume") >= 2


@pytest.mark.asyncio
async def test_weekly_deliveries_without_data_says_so(db):
    text = await agent_sources.fetch_weekly_deliveries(db, CTX)

    assert text.startswith("## Entregas da semana")
    assert "Sem dados" in text


@pytest.mark.asyncio
async def test_weekly_deliveries_lists_recent_done_tasks_and_runs_only(db):
    db.add(Project(id="p1", name="Aurora"))
    db.add_all(
        [
            Task(title="Entregou API", status="done", project_name="Aurora", updated_at=NOW - timedelta(days=1)),
            Task(title="Velha", status="done", updated_at=NOW - timedelta(days=30)),
            Task(title="Ainda aberta", status="open"),
            OrcaRun(
                id="r1",
                project_id="p1",
                branch="feat/x",
                state="done",
                pr_url="https://example.com/pr/1",
                finished_at=NOW - timedelta(days=2),
            ),
            OrcaRun(id="r2", project_id="p1", branch="feat/erro", state="error", finished_at=NOW),
        ]
    )
    await db.commit()

    text = await agent_sources.fetch_weekly_deliveries(db, CTX)

    assert "Entregou API (Aurora)" in text
    assert "Velha" not in text and "Ainda aberta" not in text
    assert "Aurora, branch feat/x, PR https://example.com/pr/1" in text
    assert "feat/erro" not in text and "Sem dados" not in text


@pytest.mark.asyncio
async def test_review_pending_without_signals_says_so(db, tmp_path, monkeypatch):
    monkeypatch.setattr(signals, "signals_dir", lambda: tmp_path)

    text = await agent_sources.fetch_review_pending(db, CTX)

    assert "Sem dados" in text


@pytest.mark.asyncio
async def test_review_pending_lists_review_signals_as_untrusted(db, tmp_path, monkeypatch):
    monkeypatch.setattr(signals, "signals_dir", lambda: tmp_path)
    for kind, title, key in (
        ("pr_review", "PR 482 aguarda seu review", "azure:pr:482"),
        ("task_atribuida", "Task 5531 atribuída", "azure:task:5531"),
        ("novidade", "Ruído", "x:1"),
    ):
        signals.append_signal(
            {
                "at": NOW.isoformat(),
                "source": "azure",
                "kind": kind,
                "severity": "info",
                "title": title,
                "dedupe_key": key,
            }
        )

    text = await agent_sources.fetch_review_pending(db, CTX)

    assert "[review de PR] PR 482 aguarda seu review" in text
    assert "[item atribuído] Task 5531 atribuída" in text
    assert "Ruído" not in text
    assert "<<<" in text


@pytest.mark.asyncio
async def test_project_milestones_without_projects_says_so(db):
    assert "Sem dados" in await agent_sources.fetch_project_milestones(db, CTX)


@pytest.mark.asyncio
async def test_project_milestones_shows_active_projects_with_deadlines(db):
    today = NOW.date()
    db.add_all(
        [
            Project(id="p1", name="Aurora", priority="high", next_action="Fechar Cume"),
            Project(id="p2", name="Antigo", status="archived"),
            Project(id="p3", name="Sem tarefas", priority="low"),
            Task(title="A", project_id="p1", status="open", end_date=today + timedelta(days=3)),
            Task(title="B", project_id="p1", status="open", end_date=today + timedelta(days=9)),
            Task(title="C", project_id="p1", status="done"),
        ]
    )
    await db.commit()

    text = await agent_sources.fetch_project_milestones(db, CTX)

    assert "Aurora [high]: próxima ação: Fechar Cume; 2 tarefa(s) aberta(s)" in text
    assert f"{today + timedelta(days=3):%d/%m}" in text
    assert "Sem tarefas [low]: próxima ação: não definida; sem tarefas abertas" in text
    assert "Antigo" not in text
    assert text.index("Aurora") < text.index("Sem tarefas")
