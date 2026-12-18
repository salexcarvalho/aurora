"""Catálogo versionado da Aurora no runtime: loader, cache, seleção, gates humanos e guarda de duplicatas."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import User, UserRole
from app.schemas.aurora_orchestrator import CapabilityGate, Squad
from app.services import aurora_catalog, aurora_gates, aurora_policy, auth
from app.services import aurora_orchestrator as orch
from app.services.aurora_catalog import SeedSquadCatalog
from app.services.aurora_catalog_yaml import CATALOG_DIR_ENV, CatalogLoadError, catalog_dir, load_yaml_catalog

BASE = "/api/aurora/orchestrator"
SQUADS_FILE = "squads.yaml"
CAPABILITIES = "capabilities"
PR_REVIEW = "Revisar o pull request e o diff do código"
CORP = "Revisar o pull request do projeto Corp EXAMPLE"
CONTENT = "Criar um artigo e escrever o texto do post para o blog"
EXPECTED_SQUADS = {"architecture", "content", "engineering", "operations", "qa", "research-decision"}


@pytest.fixture(autouse=True)
def _fresh_catalog():
    aurora_catalog.invalidate_catalog()
    yield
    aurora_catalog.invalidate_catalog()


@pytest.fixture
def catalog_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "aurora-catalog"
    shutil.copytree(catalog_dir(), target)
    monkeypatch.setenv(CATALOG_DIR_ENV, str(target))
    return target


def _capabilities() -> list[dict]:
    rows: list[dict] = []
    for path in sorted((catalog_dir() / CAPABILITIES).glob("*.yaml")):
        rows += yaml.safe_load(path.read_text(encoding="utf-8"))["capabilities"]
    return rows


# ------------------------------------------------------------------ guarda de duplicatas


def find_duplicates(capabilities: list[dict]) -> list[str]:
    """Problemas de duplicidade: id/nome repetido, entrada marcada duplicate ou id fundido que voltou."""
    problems: list[str] = []
    seen_ids: set[str] = set()
    seen_names: dict[str, str] = {}
    live_ids = {cap["id"] for cap in capabilities}
    for cap in capabilities:
        cid, name = cap["id"], cap["name"].strip().casefold()
        if cid in seen_ids:
            problems.append(f"id repetido: {cid}")
        seen_ids.add(cid)
        if name in seen_names:
            problems.append(f"nome repetido: {cid} e {seen_names[name]}")
        seen_names[name] = cid
        if cap["status"] == "duplicate" or cap.get("duplicates_of"):
            problems.append(f"duplicata não fundida: {cid}")
        problems += [f"id fundido voltou: {m['id']}" for m in cap.get("merged_from", []) if m["id"] in live_ids]
    return problems


def test_catalog_has_no_duplicates():
    assert find_duplicates(_capabilities()) == []


def _row(cid: str, name: str, **extra: object) -> dict:
    return {"id": cid, "name": name, "status": "needs_adaptation", **extra}


@pytest.mark.parametrize(
    ("rows", "fragment"),
    [
        ([_row("orion-a", "A"), _row("orion-a", "B")], "id repetido"),
        ([_row("orion-a", "Mesmo"), _row("qa-b", " mesmo ")], "nome repetido"),
        ([_row("pc-a", "A", status="duplicate", duplicates_of="orion-x")], "duplicata não fundida"),
        ([_row("qa-a", "A", merged_from=[{"id": "qa-b"}]), _row("qa-b", "B")], "id fundido voltou"),
    ],
)
def test_duplicate_guard_detects_new_duplicates(rows, fragment):
    assert any(fragment in problem for problem in find_duplicates(rows))


def test_validator_script_strict_passes():
    script = Path(__file__).resolve().parents[2] / "scripts" / "validate_aurora_catalog.py"
    result = subprocess.run([sys.executable, str(script), "--strict"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout[-500:]


def test_validator_rejects_duplicate_status(tmp_path):
    base = tmp_path / "cat"
    shutil.copytree(catalog_dir(), base)
    path = base / CAPABILITIES / "qa-squad.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("status: needs_adaptation", "status: duplicate", 1), encoding="utf-8")
    script = Path(__file__).resolve().parents[2] / "scripts" / "validate_aurora_catalog.py"
    result = subprocess.run(
        [sys.executable, str(script), "--strict", "--catalog", str(base)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1


# ------------------------------------------------------------------ loader e cache


def test_loader_builds_squads_with_lead_and_version():
    catalog = load_yaml_catalog()
    assert {squad.id for squad in catalog.list_squads()} == EXPECTED_SQUADS
    assert catalog.version.startswith("catalog-v1+")
    engineering = catalog.get("engineering")
    assert engineering is not None and engineering.lead == "orion-technical-planner"
    assert engineering.human_gates and engineering.gated_capabilities
    assert catalog.get("nao-existe") is None


def test_loader_returns_copies():
    catalog = load_yaml_catalog()
    catalog.list_squads()[0].keywords.append("mutado")
    assert "mutado" not in catalog.list_squads()[0].keywords


def test_version_changes_with_content(catalog_copy):
    before = load_yaml_catalog().version
    path = catalog_copy / "policies.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# ajuste\n", encoding="utf-8")
    assert load_yaml_catalog().version != before


def test_missing_member_raises(catalog_copy):
    path = catalog_copy / SQUADS_FILE
    path.write_text(path.read_text(encoding="utf-8").replace("lead: arch-skill-entrypoint", "lead: arch-skill-nada", 1))
    with pytest.raises(CatalogLoadError):
        load_yaml_catalog()


def test_duplicate_member_raises(catalog_copy):
    path = catalog_copy / "capabilities" / "squads100.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("status: needs_adaptation", "status: out_of_scope", 1))
    squads = catalog_copy / SQUADS_FILE
    data = yaml.safe_load(squads.read_text(encoding="utf-8"))
    first = yaml.safe_load(path.read_text(encoding="utf-8"))["capabilities"][0]["id"]
    data["squads"][0]["members"].append({"capability": first, "role": "x"})
    squads.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    with pytest.raises(CatalogLoadError):
        load_yaml_catalog()


def test_invalid_yaml_raises(catalog_copy):
    (catalog_copy / "policies.yaml").write_text("a: [", encoding="utf-8")
    with pytest.raises(CatalogLoadError):
        load_yaml_catalog()


def test_cache_and_invalidation(catalog_copy):
    first = aurora_catalog.get_catalog()
    assert aurora_catalog.get_catalog() is first
    path = catalog_copy / "policies.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# novo\n", encoding="utf-8")
    assert aurora_catalog.get_catalog().version == first.version  # cache: ainda não releu
    aurora_catalog.invalidate_catalog()
    assert aurora_catalog.get_catalog().version != first.version
    reloaded = aurora_catalog.reload_catalog()
    assert reloaded is aurora_catalog.get_catalog()


def test_invalid_catalog_falls_back_to_seed(catalog_copy):
    (catalog_copy / "catalog.yaml").write_text("version: 1\n", encoding="utf-8")
    assert isinstance(aurora_catalog.get_catalog(), SeedSquadCatalog)


def test_set_catalog_overrides_until_invalidated():
    seed = SeedSquadCatalog()
    aurora_catalog.set_catalog(seed)
    assert aurora_catalog.get_catalog() is seed
    aurora_catalog.invalidate_catalog()
    assert aurora_catalog.get_catalog() is not seed


# ------------------------------------------------------------------ seleção com o catálogo


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (PR_REVIEW, "engineering"),
        (CONTENT, "content"),
        ("Definir a arquitetura do módulo e registrar um ADR com trade-off", "architecture"),
        ("Planejar testes de regressão e cobertura com cenário e2e", "qa"),
        ("Configurar deploy do docker no pipeline e monitoramento de incidente", "operations"),
        ("Pesquisar e comparar alternativas de tecnologia e validar premissas", "research-decision"),
    ],
)
def test_runtime_catalog_routes_requests(text, expected):
    catalog = aurora_catalog.get_catalog()
    result = orch.select_squad(text, catalog)
    assert result.selected_squad_id == expected
    assert result.catalog_version == catalog.version


def test_content_squad_excluded_in_restricted_project():
    result = orch.select_squad(CONTENT, aurora_catalog.get_catalog(), project_restricted=True)
    assert {item.squad_id: item.reason for item in result.excluded}["content"] == orch.REASON_EXTERNAL
    assert result.selected_squad_id != "content"


# ------------------------------------------------------------------ gates humanos


def _steps(text: str, restricted: bool = False):
    catalog = aurora_catalog.get_catalog()
    result = orch.select_squad(text, catalog, restricted)
    return result, orch.build_steps(result, catalog.get(result.selected_squad_id))


def test_squad_gates_force_approval_steps():
    result, steps = _steps(PR_REVIEW)
    assert {gate.gate for gate in result.gates} == {"always", "before_write", "squad"}
    gate_steps = [step for step in steps if (step.action_type or "").startswith("gate_")]
    assert {step.action_type for step in gate_steps} == {f"gate_{gate.gate}" for gate in result.gates}
    assert all(step.sensitive and step.requires_approval and step.kind == "sensitive_action" for step in gate_steps)
    assert all(gate.policy_decision == aurora_policy.NEEDS_APPROVAL for gate in result.gates)
    assert steps[-1].kind == "synthesis"


def test_every_runtime_squad_requires_a_human_gate():
    catalog = aurora_catalog.get_catalog()
    for squad in catalog.list_squads():
        assert aurora_gates.required_gates(squad), squad.id


def test_restricted_extension_gates_only_in_restricted_project():
    squad = aurora_catalog.get_catalog().get("engineering")
    restricted_ids = {gate.id for gate in squad.gated_capabilities if gate.restricted}
    assert restricted_ids
    outside = {src for gate in aurora_gates.required_gates(squad, False) for src in gate.sources}
    inside = {src for gate in aurora_gates.required_gates(squad, True) for src in gate.sources}
    assert not {f"capability:{cid}" for cid in restricted_ids} & outside
    assert {f"capability:{cid}" for cid in restricted_ids} <= inside


def test_policy_denies_write_gates_in_restricted_project():
    result, steps = _steps(CORP, restricted=True)
    decisions = {gate.gate: gate.policy_decision for gate in result.gates}
    assert decisions["before_write"] == aurora_policy.DENY
    assert decisions["squad"] == aurora_policy.NEEDS_APPROVAL
    denied = [step for step in steps if step.action_type == "gate_before_write"]
    assert denied and denied[0].requires_approval and "negado pela política" in denied[0].title


def test_gate_decision_never_allows_without_signed_approval():
    for gate in aurora_policy.GATE_KINDS:
        assert aurora_policy.gate_decision(gate).decision == aurora_policy.NEEDS_APPROVAL


def test_custom_squad_with_capability_gate():
    squad = Squad(
        id="x",
        name="X",
        domains=["qa"],
        keywords=["teste"],
        gated_capabilities=[CapabilityGate(id="qa-a", gate="always", risk_level="high")],
    )
    requirements = aurora_gates.required_gates(squad)
    assert [(item.gate, item.sources) for item in requirements] == [("always", ["capability:qa-a"])]


def test_seed_squads_have_no_catalog_gates():
    seed = SeedSquadCatalog()
    assert all(aurora_gates.required_gates(squad) == [] for squad in seed.list_squads())


# ------------------------------------------------------------------ API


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


async def test_reload_endpoint_requires_write_permission(client, session_factory):
    async with await _client_for(session_factory, "viewer") as viewer:
        assert (await viewer.post(f"{BASE}/catalog/reload")).status_code == 403
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.post(f"{BASE}/catalog/reload")).status_code == 401


async def test_reload_endpoint_refreshes_catalog(client, catalog_copy):
    before = (await client.get(f"{BASE}/squads")).json()["catalog_version"]
    path = catalog_copy / "policies.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# editado\n", encoding="utf-8")
    assert (await client.get(f"{BASE}/squads")).json()["catalog_version"] == before
    reloaded = await client.post(f"{BASE}/catalog/reload")
    assert reloaded.status_code == 200
    assert reloaded.json()["squads"] == len(EXPECTED_SQUADS)
    assert reloaded.json()["catalog_version"] != before
    assert (await client.get(f"{BASE}/squads")).json()["catalog_version"] == reloaded.json()["catalog_version"]


async def test_plan_carries_gate_steps_and_catalog_version(client):
    plan = (await client.post(f"{BASE}/plans", json={"request_text": PR_REVIEW})).json()
    assert plan["status"] == "pending_approval"
    assert plan["catalog_version"].startswith("catalog-v1+")
    gates = [step for step in plan["steps"] if (step["action_type"] or "").startswith("gate_")]
    assert gates and all(step["sensitive"] and step["requires_approval"] for step in gates)
    assert {gate["gate"] for gate in plan["selection"]["gates"]} == {"always", "before_write", "squad"}
