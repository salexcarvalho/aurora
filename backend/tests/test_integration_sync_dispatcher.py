from __future__ import annotations

from app.services import integration_sync


async def test_dispatcher_is_alive_reflects_task_lifecycle():
    dispatcher = integration_sync.IntegrationDispatcher()
    assert dispatcher.is_alive() is False
    await dispatcher.start()
    assert dispatcher.is_alive() is True
    await dispatcher.stop()
    assert dispatcher.is_alive() is False
