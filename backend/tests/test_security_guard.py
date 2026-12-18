import pytest

from app.services import security_guard


@pytest.mark.parametrize(
    "action",
    [
        "rodar rm -rf /tmp/coisa",
        "git push origin main",
        "git reset --hard HEAD~1",
        "docker system prune",
        "fazer deploy em produção",
        "publicar post no Instagram",
        "coletar cookies do navegador",
        "alterar o .env",
        "drop table users",
    ],
)
def test_blocks_forbidden(action):
    result = security_guard.review([action])
    assert result.has_block
    assert result.actions[0].blocked
    assert result.actions[0].reason == security_guard.BLOCK_MESSAGE


@pytest.mark.parametrize(
    "action",
    [
        "Revisar a proposta comercial do ARS Digital",
        "Priorizar tarefas de prioridade high",
        "Atualizar a próxima ação dos projetos",
    ],
)
def test_allows_benign(action):
    result = security_guard.review([action])
    assert not result.has_block
    assert not result.actions[0].blocked


def test_mixed_list():
    result = security_guard.review(["Revisar projeto", "git push"])
    assert [a.blocked for a in result.actions] == [False, True]
