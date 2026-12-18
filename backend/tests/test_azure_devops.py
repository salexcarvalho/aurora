"""Azure DevOps somente leitura: WIQL por projeto, batch, PAT nunca exposto e lista fixa de chamadas."""

from __future__ import annotations

import base64
import json
import logging

import httpx
import pytest

from app.services import azure_devops
from app.services.azure_devops import AzureConfig, AzureError, AzureReadOnlyViolation

PAT = "pat-super-secreto-0123456789"
CONFIG = AzureConfig("minhaorg", PAT)


class Recorder:
    def __init__(self, responses: dict[tuple[str, str], httpx.Response | dict]) -> None:
        self.responses = responses
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        for (method, suffix), payload in self.responses.items():
            if request.method == method and path.endswith(suffix):
                return payload if isinstance(payload, httpx.Response) else httpx.Response(200, json=payload)
        return httpx.Response(404, json={"message": "sem rota"})


def _row(item_id: int, project: str, due: str | None = None, target: str | None = None) -> dict:
    fields = {
        "System.Id": item_id,
        "System.Title": f"Item {item_id}",
        "System.State": "Active",
        "System.WorkItemType": "Task",
        "System.TeamProject": project,
        "System.IterationPath": f"{project}\\Sprint 5",
    }
    if due:
        fields["Microsoft.VSTS.Scheduling.DueDate"] = due
    if target:
        fields["Microsoft.VSTS.Scheduling.TargetDate"] = target
    return {"id": item_id, "fields": fields}


@pytest.fixture
def azure(monkeypatch):
    def install(responses):
        recorder = Recorder(responses)
        monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(recorder))
        return recorder

    yield install
    monkeypatch.setattr(azure_devops, "_transport", None)


def test_normalize_organization():
    assert azure_devops.normalize_organization("minhaorg") == "minhaorg"
    assert azure_devops.normalize_organization("https://dev.azure.com/minhaorg/") == "minhaorg"
    assert azure_devops.normalize_organization("https://dev.azure.com/minhaorg/Projeto") == "minhaorg"
    assert azure_devops.normalize_organization("https://evil.example.com/minhaorg") is None
    assert azure_devops.normalize_organization("com espaço") is None
    assert azure_devops.normalize_organization("") is None
    assert azure_devops.normalize_organization(None) is None


def test_wiql_filters_me_current_iteration_and_closed_states():
    query = azure_devops.build_wiql("Meu 'Projeto'")
    assert "@Me" in query and "@CurrentIteration" in query
    assert "NOT IN ('Closed', 'Done', 'Removed')" in query
    assert "'Meu ''Projeto'''" in query  # aspas escapadas


async def test_fetch_lista_projetos_roda_wiql_por_projeto_e_traz_os_campos(azure):
    recorder = azure(
        {
            ("GET", "/_apis/projects"): {"value": [{"name": "Alfa"}, {"name": "Beta"}]},
            ("POST", "/Alfa/_apis/wit/wiql"): {"workItems": [{"id": 11}, {"id": 12}]},
            ("POST", "/Beta/_apis/wit/wiql"): {"workItems": [{"id": 21}]},
            ("POST", "/_apis/wit/workitemsbatch"): {
                "value": [
                    _row(12, "Alfa", due="2026-11-20T00:00:00Z"),
                    _row(11, "Alfa"),
                    _row(21, "Beta", target="2026-11-18T00:00:00Z"),
                ]
            },
        }
    )

    items = await azure_devops.fetch_my_items(CONFIG)

    assert [i["id"] for i in items] == [21, 12, 11]  # com prazo primeiro, por prazo; sem prazo no fim
    first = items[0]
    assert first == {
        "id": 21,
        "title": "Item 21",
        "state": "Active",
        "type": "Task",
        "project": "Beta",
        "iteration": "Beta\\Sprint 5",
        "due": "2026-11-18",
        "url": "https://dev.azure.com/minhaorg/Beta/_workitems/edit/21",
    }
    assert items[1]["due"] == "2026-11-20"
    assert items[2]["due"] is None
    for call in recorder.calls:
        assert call.url.params["api-version"] == "7.1"
        assert call.headers["Authorization"] == "Basic " + base64.b64encode(f":{PAT}".encode()).decode()
        assert (call.method, call.url.path.split("/_apis", 1)[1]) in {
            ("GET", "/projects"),
            ("POST", "/wit/wiql"),
            ("POST", "/wit/workitemsbatch"),
        }
    batch = next(c for c in recorder.calls if c.url.path.endswith("workitemsbatch"))
    assert json.loads(batch.content)["ids"] == [11, 12, 21]


async def test_filtro_de_projetos_evita_listar_projetos(azure):
    recorder = azure(
        {
            ("POST", "/Alfa/_apis/wit/wiql"): {"workItems": []},
        }
    )

    items = await azure_devops.fetch_my_items(AzureConfig("minhaorg", PAT, ("Alfa",)))

    assert items == []
    assert [c.method for c in recorder.calls] == ["POST"]  # sem batch quando não há ids


async def test_projeto_com_erro_nao_derruba_os_demais(azure):
    azure(
        {
            ("POST", "/Alfa/_apis/wit/wiql"): httpx.Response(500, json={"message": "falha com " + PAT}),
            ("POST", "/Beta/_apis/wit/wiql"): {"workItems": [{"id": 5}]},
            ("POST", "/_apis/wit/workitemsbatch"): {"value": [_row(5, "Beta")]},
        }
    )

    items = await azure_devops.fetch_my_items(AzureConfig("minhaorg", PAT, ("Alfa", "Beta")))

    assert [i["id"] for i in items] == [5]


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, "recusou o PAT"), (403, "recusou o PAT"), (404, "não encontrado"), (500, "HTTP 500")],
)
async def test_erro_http_vira_mensagem_curta_sem_pat_nem_corpo(azure, caplog, status, expected):
    azure({("GET", "/_apis/connectionData"): httpx.Response(status, text=f"corpo com {PAT}")})
    caplog.set_level(logging.DEBUG)

    with pytest.raises(AzureError) as raised:
        await azure_devops.whoami(CONFIG)

    assert expected in str(raised.value)
    assert PAT not in str(raised.value) and PAT not in caplog.text


async def test_timeout_e_rede_fora_viram_erro_controlado(monkeypatch):
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("lento", request=request)

    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(boom))
    with pytest.raises(AzureError, match="a tempo"):
        await azure_devops.whoami(CONFIG)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("fora", request=request)

    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(down))
    with pytest.raises(AzureError, match="inacessível"):
        await azure_devops.whoami(CONFIG)


async def test_whoami_devolve_nome_de_exibicao(azure):
    azure({("GET", "/_apis/connectionData"): {"authenticatedUser": {"providerDisplayName": "Usuário C."}}})
    assert await azure_devops.whoami(CONFIG) == "Usuário C."


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("PATCH", "https://dev.azure.com/o/_apis/wit/workitems/1"),
        ("DELETE", "https://dev.azure.com/o/_apis/wit/workitems/1"),
        ("PUT", "https://dev.azure.com/o/P/_apis/wit/wiql"),
        ("POST", "https://dev.azure.com/o/_apis/wit/workitems/$Task"),
        ("GET", "https://dev.azure.com/o/_apis/git/repositories"),
    ],
)
async def test_chamadas_de_escrita_sao_bloqueadas_antes_de_sair(azure, method, url):
    recorder = azure({})
    async with httpx.AsyncClient(transport=httpx.MockTransport(recorder)) as client:
        with pytest.raises(AzureReadOnlyViolation):
            await azure_devops._request(client, CONFIG, method, url)
    assert recorder.calls == []


async def test_secao_nao_configurada_e_com_erro():
    assert await azure_devops.section_for(None) == {"configured": False, "items": [], "count": 0}


async def test_secao_com_erro_traz_mensagem_e_nunca_o_pat(azure):
    azure({("GET", "/_apis/projects"): httpx.Response(401)})

    section = await azure_devops.section_for(CONFIG)

    assert section["configured"] is True and section["count"] == 0
    assert "PAT" in section["error"] and PAT not in json.dumps(section)


async def test_secao_limita_itens_e_conta_todos(azure):
    ids = list(range(1, 15))
    azure(
        {
            ("POST", "/Alfa/_apis/wit/wiql"): {"workItems": [{"id": i} for i in ids]},
            ("POST", "/_apis/wit/workitemsbatch"): {"value": [_row(i, "Alfa") for i in ids]},
        }
    )

    section = await azure_devops.section_for(AzureConfig("minhaorg", PAT, ("Alfa",)), limit=3)

    assert section["count"] == 14 and len(section["items"]) == 3
