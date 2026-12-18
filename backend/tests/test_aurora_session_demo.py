"""Demo executável: criação -> contexto -> tarefa -> aprovação -> despacho -> handoff -> retomada.

Roda com `pytest -s tests/test_aurora_session_demo.py` para ver a linha do tempo. Usa cliente de
assinatura falso; nenhum subagente, processo, git ou CLI real é executado.
"""

from __future__ import annotations

from app.main import app
from app.routers.aurora_session import get_suggest_client

BASE = "/api/aurora/sessions"
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


async def _fake_opus(system: str, prompt: str, model: str) -> str:
    assert model == OPUS
    return "1. Revisar o handoff do endpoint\n2. Pedir aprovação humana antes de abrir o PR"


async def test_demo_session_end_to_end(client):
    app.dependency_overrides[get_suggest_client] = lambda: _fake_opus
    try:
        sid = (await client.post(BASE, json={"title": "Entrega V6 — sessão orquestradora"})).json()["id"]
        await client.post(f"{BASE}/{sid}/context", json={"kind": "goal", "content": "Expor API de sessões"})
        await client.post(f"{BASE}/{sid}/context", json={"kind": "constraint", "content": "Sem push/merge/deploy"})
        await client.post(
            f"{BASE}/{sid}/decisions",
            json={"title": "Eventos append-only", "rationale": "auditoria", "alternatives": ["log em arquivo"]},
        )

        mechanical = (
            await client.post(
                f"{BASE}/{sid}/tasks",
                json={
                    "objective": "Renomear constantes",
                    "acceptance_criteria": ["lint limpo"],
                    "executor_model": HAIKU,
                    "risk": "low",
                    "mechanical": True,
                },
            )
        ).json()
        feature = (
            await client.post(
                f"{BASE}/{sid}/tasks",
                json={
                    "objective": "Implementar endpoint de handoff",
                    "minimal_context": "Só routers/aurora_session.py",
                    "limits": ["não tocar em config.py"],
                    "acceptance_criteria": ["testes verdes", "ruff limpo"],
                    "worktree": "orca/workspaces/aurora/Aurora-G-Sessao-Orquestradora",
                    "sensitive_actions": ["open_pr"],
                },
            )
        ).json()
        assert mechanical["executor_model"] == HAIKU and mechanical["status"] == "ready"
        assert feature["executor_model"] == SONNET and feature["status"] == "pending_approval"

        assert (await client.post(f"{BASE}/tasks/{feature['id']}/dispatch")).status_code == 409
        await client.post(f"{BASE}/tasks/{feature['id']}/decision", json={"decision": "approved", "note": "ok"})
        packet = (await client.post(f"{BASE}/tasks/{feature['id']}/dispatch")).json()
        assert packet["executes_automatically"] is False

        await client.post(
            f"{BASE}/tasks/{feature['id']}/handoff",
            json={
                "summary": "Endpoint implementado; testes verdes.",
                "next_steps": ["Revisar diff", "Aprovar abertura de PR"],
                "artifacts": [{"kind": "commit", "label": "feat: handoff", "uri": "git:deadbee"}],
            },
        )

        resumed = (await client.post(f"{BASE}/{sid}/resume", json={"suggest": True})).json()
        events = (await client.get(f"{BASE}/{sid}/events")).json()
    finally:
        app.dependency_overrides.pop(get_suggest_client, None)

    print("\n== Demo sessão orquestradora ==")
    print(f"sessão {sid[:8]} | orquestrador {resumed['session']['orchestrator_model']}")
    print(f"contexto ativo: {len(resumed['active_context'])} | decisões: {len(resumed['decisions'])}")
    print("tarefas por status:", {k: len(v) for k, v in resumed["tasks_by_status"].items()})
    print("último handoff:", resumed["recent_handoffs"][0]["summary"])
    print("sugestão do Opus (assinatura):", resumed["suggestion"]["text"].splitlines()[0])
    print("eventos:", " > ".join(e["type"] for e in events))

    assert resumed["tasks_by_status"].keys() == {"ready", "handed_off"}
    assert resumed["recent_handoffs"][0]["artifacts"][0]["uri"] == "git:deadbee"
    assert resumed["suggestion"]["requested"] is True and resumed["suggestion"]["error"] is None
    assert [e["type"] for e in events][-3:] == ["artifact.added", "task.handed_off", "session.resumed"]
