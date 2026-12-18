from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import app
from app.models import Project, User, UserRole
from app.schemas.aurora_orchestrator import (
    MODEL_MECHANICAL,
    MODEL_ORCHESTRATOR,
    MODEL_SUBAGENT,
    PlanStep,
)
from app.services import aurora_orchestrator as orch
from app.services import auth
from app.services.aurora_catalog import SeedSquadCatalog

BASE = "/api/aurora/orchestrator"
CONTENT = "Criar um artigo e escrever o texto do post para o blog"
PR_REVIEW = "Revisar o pull request e o diff do código"
ARCH = "Definir a arquitetura do módulo e registrar um ADR com trade-off"
QA = "Planejar testes de regressão e cobertura com cenário e2e"
OPS = "Configurar deploy do docker no pipeline e monitoramento de incidente"
CORP = "Revisar o pull request do projeto Corp EXAMPLE"
GIBBERISH = "xyzzy plugh lorem"


@pytest.fixture
def catalog():
    return SeedSquadCatalog()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (CONTENT, "content-studio"),
        (PR_REVIEW, "pr-review-squad"),
        (ARCH, "architecture-council"),
        (QA, "qa-squad"),
        (OPS, "ops-squad"),
    ],
)
def test_selection_by_domain(catalog, text, expected):
    result = orch.select_squad(text, catalog)
    assert result.selected_squad_id == expected
    assert result.human_fallback is False
    assert result.ranking[0].reasons
    assert result.criteria["min_confidence"] == orch.MIN_CONFIDENCE
    assert result.catalog_version == catalog.version


def test_corp_blocked_outside_restricted_project(catalog):
    result = orch.select_squad(CORP, catalog, project_restricted=False)
    assert result.selected_squad_id == "pr-review-squad"
    excluded = {item.squad_id: item.reason for item in result.excluded}
    assert excluded["corp-delivery-squad"] == orch.REASON_RESTRICTED
    assert "corp-delivery-squad" not in [item.squad_id for item in result.ranking]


def test_corp_allowed_in_restricted_project(catalog):
    result = orch.select_squad(CORP, catalog, project_restricted=True)
    assert result.selected_squad_id == "corp-delivery-squad"
    excluded = {item.squad_id: item.reason for item in result.excluded}
    assert excluded["publication-squad"] == orch.REASON_EXTERNAL


def test_human_fallback_no_match(catalog):
    result = orch.select_squad(GIBBERISH, catalog)
    assert result.human_fallback is True
    assert result.selected_squad_id is None
    assert result.fallback_reason == orch.FALLBACK_NO_MATCH
    steps = orch.build_steps(result, None)
    assert [step.kind for step in steps] == ["human_triage"]
    assert steps[0].model is None


def test_human_fallback_low_confidence(catalog):
    result = orch.select_squad("cenario", catalog)
    assert result.human_fallback is True
    assert result.fallback_reason == orch.FALLBACK_LOW_CONFIDENCE


def test_human_fallback_ambiguous(catalog):
    result = orch.select_squad("revisar o pull request e os testes de regressao", catalog)
    assert result.human_fallback is True
    assert result.fallback_reason == orch.FALLBACK_AMBIGUOUS
    assert result.selected_squad_id is None


def test_determinism(catalog):
    first = orch.select_squad(QA, catalog, project_restricted=True)
    second = orch.select_squad(QA, SeedSquadCatalog(), project_restricted=True)
    assert first.model_dump() == second.model_dump()


def test_sensitive_actions_create_approval_steps(catalog):
    result = orch.select_squad("Publicar o artigo do blog e fazer push do texto", catalog)
    squad = catalog.get(result.selected_squad_id) if result.selected_squad_id else None
    steps = orch.build_steps(result, squad)
    sensitive = [step for step in steps if step.sensitive]
    assert sensitive
    assert all(step.requires_approval and step.model != MODEL_MECHANICAL for step in sensitive)


def test_standard_steps_follow_model_policy(catalog):
    result = orch.select_squad(ARCH, catalog)
    steps = orch.build_steps(result, catalog.get(result.selected_squad_id))
    by_kind = {step.kind: step for step in steps}
    assert by_kind["routing"].model == MODEL_ORCHESTRATOR
    assert by_kind["synthesis"].model == MODEL_ORCHESTRATOR
    assert by_kind["architecture"].model == MODEL_SUBAGENT
    assert by_kind["mechanical"].model == MODEL_MECHANICAL
    assert by_kind["review_final"].model != MODEL_MECHANICAL


@pytest.mark.parametrize("kind", ["architecture", "review_final", "analysis"])
def test_haiku_forbidden_outside_mechanical(kind):
    with pytest.raises(ValidationError):
        PlanStep(position=1, title="x", kind=kind, model=MODEL_MECHANICAL)


def test_haiku_forbidden_in_sensitive_mechanical():
    with pytest.raises(ValidationError):
        PlanStep(
            position=1, title="x", kind="mechanical", model=MODEL_MECHANICAL, sensitive=True, requires_approval=True
        )


def test_sensitive_requires_approval_flag():
    with pytest.raises(ValidationError):
        PlanStep(position=1, title="x", kind="sensitive_action", model=MODEL_SUBAGENT, sensitive=True)
    with pytest.raises(ValidationError):
        PlanStep(position=1, title="x", kind="analysis", model=MODEL_SUBAGENT, sensitive=True)


def test_opus_reserved_for_orchestrator():
    with pytest.raises(ValidationError):
        PlanStep(position=1, title="x", kind="analysis", model=MODEL_ORCHESTRATOR)
    with pytest.raises(ValidationError):
        PlanStep(position=1, title="x", kind="routing", model=MODEL_SUBAGENT)


async def _client_for(session_factory, role: str) -> AsyncClient:
    async with session_factory() as session:
        user = User(email=f"{role}@example.com", name=role, password_hash=auth.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role))
        await session.commit()
        token = auth.create_access_token(user, await auth.user_permissions(session, user.id))
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def test_endpoints_require_authentication(client):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get(f"{BASE}/squads")).status_code == 401
        assert (await anon.post(f"{BASE}/simulate", json={"request_text": CONTENT})).status_code == 401
        assert (await anon.post(f"{BASE}/plans", json={"request_text": CONTENT})).status_code == 401
        assert (await anon.get(f"{BASE}/plans/x")).status_code == 401


async def test_viewer_reads_but_cannot_write(client, session_factory):
    async with await _client_for(session_factory, "viewer") as viewer:
        assert (await viewer.get(f"{BASE}/squads")).status_code == 200
        assert (await viewer.post(f"{BASE}/simulate", json={"request_text": CONTENT})).status_code == 200
        assert (await viewer.post(f"{BASE}/plans", json={"request_text": CONTENT})).status_code == 403
        assert (await viewer.post(f"{BASE}/plans/x/decision", json={"decision": "approved"})).status_code == 403


async def test_list_and_simulate_do_not_persist(client, session_factory):
    listing = await client.get(f"{BASE}/squads")
    assert listing.status_code == 200
    assert len(listing.json()["squads"]) == 6
    simulated = await client.post(f"{BASE}/simulate", json={"request_text": QA})
    assert simulated.json()["selected_squad_id"] == "qa"
    from sqlalchemy import func, select

    from app.models import AuroraPlan

    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(AuroraPlan))).scalar_one() == 0


async def test_create_plan_always_pending_and_not_executed(client):
    response = await client.post(
        f"{BASE}/plans", json={"request_text": "Publicar o artigo do blog e fazer push do texto"}
    )
    assert response.status_code == 201
    plan = response.json()
    assert plan["status"] == "pending_approval"
    assert plan["approval"]["status"] == "pending"
    assert plan["approval"]["audit_trail"][0]["event"] == "plan_created"
    assert plan["catalog_version"] == plan["selection"]["catalog_version"]
    assert all(step["status"] == "planned" for step in plan["steps"])
    assert any(step["sensitive"] and step["requires_approval"] for step in plan["steps"])
    fetched = await client.get(f"{BASE}/plans/{plan['id']}")
    assert fetched.json()["id"] == plan["id"]
    assert (await client.get(f"{BASE}/plans/inexistente")).status_code == 404


async def test_client_cannot_self_declare_restricted(client):
    response = await client.post(f"{BASE}/simulate", json={"request_text": CORP, "project_restricted": True})
    assert response.json()["project_restricted"] is False
    assert response.json()["selected_squad_id"] == "engineering"


async def test_restricted_project_comes_from_registry(client, session_factory):
    async with session_factory() as session:
        session.add(Project(id="p-corp", name="Corp X", project_group="corp"))
        session.add(Project(id="p-risk", name="Risco", risk="restricted"))
        session.add(Project(id="p-ok", name="Pessoal", project_group="pessoal"))
        await session.commit()
    for project_id, restricted in (("p-corp", True), ("p-risk", True), ("p-ok", False)):
        response = await client.post(f"{BASE}/simulate", json={"request_text": CORP, "project_id": project_id})
        assert response.json()["selected_squad_id"] == "engineering"
        assert response.json()["project_restricted"] is restricted
    missing = await client.post(f"{BASE}/simulate", json={"request_text": CORP, "project_id": "nao-existe"})
    assert missing.status_code == 404


async def test_fallback_plan_cannot_be_approved(client):
    plan = (await client.post(f"{BASE}/plans", json={"request_text": GIBBERISH})).json()
    assert plan["human_fallback"] is True
    assert plan["squad_id"] is None
    assert plan["status"] == "pending_approval"
    denied = await client.post(f"{BASE}/plans/{plan['id']}/decision", json={"decision": "approved"})
    assert denied.status_code == 409


async def test_decision_only_changes_status(client):
    plan = (await client.post(f"{BASE}/plans", json={"request_text": QA})).json()
    decided = await client.post(f"{BASE}/plans/{plan['id']}/decision", json={"decision": "approved", "note": "ok"})
    assert decided.status_code == 200
    body = decided.json()
    assert body["status"] == "approved"
    assert body["approval"]["decided_by"]
    assert body["approval"]["audit_trail"][-1]["event"] == "plan_approved"
    assert all(step["status"] == "planned" for step in body["steps"])
    again = await client.post(f"{BASE}/plans/{plan['id']}/decision", json={"decision": "rejected"})
    assert again.status_code == 409
