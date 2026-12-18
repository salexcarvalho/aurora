"""Gatilhos automáticos da sincronização de projetos (Fase 3, AC20): boot, intervalo, parada limpa e refresh-on-miss.

Sem `sleep` real: o relógio é substituído por `ProjectSyncDispatcher._wait` e a sincronização por um dublê.
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import get_settings
from app.services import project_sync
from app.services.project_sync import STATUS_HOST_DOWN, STATUS_OK, ProjectSyncDispatcher, SyncBusy, SyncSummary


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "project_sync_enabled", True)
    monkeypatch.setattr(settings, "project_sync_interval_seconds", 1800.0)
    monkeypatch.setattr(settings, "project_sync_boot_delay_seconds", 20.0)
    monkeypatch.setattr(settings, "project_sync_refresh_cooldown_seconds", 300.0)
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    project_sync.reset_refresh_cooldown()


class FakeClock:
    """Registra as esperas e para o laço depois de `ticks` esperas (simula o shutdown)."""

    def __init__(self, dispatcher: ProjectSyncDispatcher, stop_after: int) -> None:
        self.waits: list[float] = []
        self.dispatcher = dispatcher
        self.stop_after = stop_after

    async def wait(self, seconds: float) -> bool:
        self.waits.append(seconds)
        if len(self.waits) >= self.stop_after:
            self.dispatcher._stop.set()
        return self.dispatcher._stop.is_set()


def fake_sync(monkeypatch: pytest.MonkeyPatch, results: list[object]) -> list[str]:
    triggers: list[str] = []

    async def _sync(session, *, trigger: str, actor_id: str | None = None):
        triggers.append(trigger)
        outcome = results[min(len(triggers), len(results)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(project_sync, "sync_projects", _sync)
    return triggers


def make_dispatcher(monkeypatch: pytest.MonkeyPatch, stop_after: int) -> tuple[ProjectSyncDispatcher, FakeClock]:
    dispatcher = ProjectSyncDispatcher()
    clock = FakeClock(dispatcher, stop_after)
    monkeypatch.setattr(dispatcher, "_wait", clock.wait)
    return dispatcher, clock


async def test_boot_espera_o_atraso_e_depois_repete_no_intervalo(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary(status=STATUS_OK)])
    dispatcher, clock = make_dispatcher(monkeypatch, stop_after=3)

    await dispatcher._run()

    assert clock.waits == [20.0, 1800.0, 1800.0]
    assert triggers == ["boot", "timer"]


async def test_intervalo_minimo_de_300_segundos(session_factory, monkeypatch):
    monkeypatch.setattr(get_settings(), "project_sync_interval_seconds", 300.0)
    fake_sync(monkeypatch, [SyncSummary()])
    dispatcher, clock = make_dispatcher(monkeypatch, stop_after=2)
    monkeypatch.setattr(project_sync, "MIN_INTERVAL_SECONDS", 450.0)

    await dispatcher._run()

    assert clock.waits == [20.0, 450.0]


async def test_host_fora_no_boot_tenta_de_novo_com_backoff_curto(session_factory, monkeypatch):
    down = SyncSummary(status=STATUS_HOST_DOWN)
    triggers = fake_sync(monkeypatch, [down, down, SyncSummary(status=STATUS_OK)])
    dispatcher, clock = make_dispatcher(monkeypatch, stop_after=4)

    await dispatcher._run()

    assert triggers == ["boot", "boot", "boot"]  # o 3º deu certo: o próximo só no intervalo (parada simulada)
    assert clock.waits == [20.0, 30.0, 60.0, 1800.0]


async def test_host_fora_no_intervalo_nao_faz_retry_nem_derruba_o_laco(session_factory, monkeypatch):
    triggers = fake_sync(
        monkeypatch, [SyncSummary(), SyncSummary(status=STATUS_HOST_DOWN), RuntimeError("falha"), SyncBusy("ocupado")]
    )
    dispatcher, clock = make_dispatcher(monkeypatch, stop_after=5)

    await dispatcher._run()

    assert triggers == ["boot", "timer", "timer", "timer"]
    assert clock.waits == [20.0, 1800.0, 1800.0, 1800.0, 1800.0]


async def test_parada_durante_o_atraso_de_boot_nao_sincroniza(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary()])
    dispatcher, _ = make_dispatcher(monkeypatch, stop_after=1)

    await dispatcher._run()

    assert triggers == []


async def test_start_nao_bloqueia_e_stop_encerra_limpo(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary()])
    monkeypatch.setattr(get_settings(), "project_sync_boot_delay_seconds", 600.0)
    dispatcher = ProjectSyncDispatcher()

    await asyncio.wait_for(dispatcher.start(), timeout=1)
    assert dispatcher.is_alive() is True
    await dispatcher.start()  # segunda chamada não cria outra tarefa
    await asyncio.wait_for(dispatcher.stop(), timeout=1)

    assert dispatcher.is_alive() is False and triggers == []


async def test_desligado_por_env_ou_sem_controle_do_host_nao_faz_nada(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary()])
    monkeypatch.setattr(get_settings(), "project_sync_enabled", False)
    dispatcher = ProjectSyncDispatcher()
    await dispatcher.start()
    assert dispatcher.is_alive() is False

    monkeypatch.setattr(get_settings(), "project_sync_enabled", True)
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    await dispatcher.start()
    assert dispatcher.is_alive() is False
    await dispatcher.stop()
    assert triggers == []


async def test_wait_devolve_true_quando_pedem_parada(session_factory):
    dispatcher = ProjectSyncDispatcher()
    assert await dispatcher._wait(0.01) is False
    dispatcher._stop.set()
    assert await dispatcher._wait(5) is True


# ------------------------------------------------------------------ refresh-on-miss


async def test_refresh_on_miss_roda_uma_vez_por_janela(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary(status=STATUS_OK, novos=1)])

    first = await project_sync.refresh_on_miss()
    second = await project_sync.refresh_on_miss()

    assert first is not None and first.novos == 1
    assert second is None and triggers == ["voz"]


async def test_refresh_on_miss_volta_a_rodar_depois_da_janela(session_factory, monkeypatch):
    triggers = fake_sync(monkeypatch, [SyncSummary()])

    assert await project_sync.refresh_on_miss() is not None
    monkeypatch.setattr(project_sync, "_last_refresh_at", project_sync._last_refresh_at - 299)
    assert await project_sync.refresh_on_miss() is None
    monkeypatch.setattr(project_sync, "_last_refresh_at", project_sync._last_refresh_at - 2)
    assert await project_sync.refresh_on_miss() is not None
    assert triggers == ["voz", "voz"]


async def test_refresh_on_miss_nao_levanta_e_respeita_desligado_e_ocupado(session_factory, monkeypatch):
    fake_sync(monkeypatch, [RuntimeError("falha")])
    assert await project_sync.refresh_on_miss() is None  # exceção engolida

    project_sync.reset_refresh_cooldown()
    fake_sync(monkeypatch, [SyncBusy("ocupado")])
    assert await project_sync.refresh_on_miss() is None

    project_sync.reset_refresh_cooldown()
    triggers = fake_sync(monkeypatch, [SyncSummary()])
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    assert await project_sync.refresh_on_miss() is None
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setattr(get_settings(), "project_sync_enabled", False)
    assert await project_sync.refresh_on_miss() is None
    assert triggers == []
