"""Personal Command Center — FastAPI app."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import SessionLocal
from app.routers import (
    agents,
    ai_providers,
    aurora,
    aurora_agenda,
    aurora_briefing,
    aurora_chat,
    aurora_meetbot,
    aurora_morning,
    aurora_orchestrator,
    aurora_runs,
    aurora_session,
    aurora_signals,
    aurora_sino,
    aurora_studio,
    aurora_uptime,
    aurora_weather,
    auth,
    automations,
    autonomous,
    briefing,
    health,
    instagram,
    integration_auth,
    integrations,
    knowledge,
    local_agents,
    local_projects,
    memories,
    performance,
    personal,
    projects,
    prompts,
    radar_ia,
    reports,
    squads,
    stt,
    stt_remote,
    system,
    tasks,
    tool_shortcuts,
    tts,
)
from app.services import (
    agenda_sync,
    ai_provider_store,
    aurora_heartbeat,
    automation_runs,
    branding,
    briefing_jobs,
    claude_cli,
    integration_sync,
    morning_briefing,
    observability,
    orca_runs,
    project_sync,
    squad_jobs,
    studio_retention,
    telegram_bot,
    tts_engine,
    uptime_check,
    weather_sync,
)
from app.services import auth as auth_service
from app.services import stt as stt_service

settings = get_settings()
brand = branding.active_profile()
observability.configure_logging(settings)


async def _warm_voice_services() -> None:
    await asyncio.gather(
        stt_service.warmup(),
        return_exceptions=True,
    )


async def _warm_claude_cli() -> None:
    await asyncio.gather(claude_cli.warmup(), return_exceptions=True)


async def _warm_tts() -> None:
    await asyncio.gather(tts_engine.warmup(), return_exceptions=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    auth_service.validate_auth_configuration()
    async with SessionLocal() as session:
        await auth_service.ensure_roles_and_permissions(session)
        await auth_service.bootstrap_from_env(session)
        await ai_provider_store.refresh_snapshot(session)
        await automation_runs.mark_interrupted(session)
    await briefing_jobs.dispatcher.start()
    await integration_sync.dispatcher.start()
    await agenda_sync.dispatcher.start()
    await weather_sync.dispatcher.start()
    await uptime_check.dispatcher.start()
    await aurora_heartbeat.dispatcher.start()
    await morning_briefing.dispatcher.start()
    await orca_runs.dispatcher.start()
    await squad_jobs.dispatcher.start()
    await studio_retention.dispatcher.start()
    await telegram_bot.dispatcher.start()
    await project_sync.dispatcher.start()
    voice_warmup_task = asyncio.create_task(_warm_voice_services(), name="voice-warmup")
    cli_warmup_task = asyncio.create_task(_warm_claude_cli(), name="claude-cli-warmup")
    tts_warmup_task = asyncio.create_task(_warm_tts(), name="tts-warmup")
    try:
        yield
    finally:
        if not tts_warmup_task.done():
            tts_warmup_task.cancel()
        with suppress(asyncio.CancelledError):
            await tts_warmup_task
        if not voice_warmup_task.done():
            voice_warmup_task.cancel()
        with suppress(asyncio.CancelledError):
            await voice_warmup_task
        if not cli_warmup_task.done():
            cli_warmup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cli_warmup_task
        await project_sync.dispatcher.stop()
        await telegram_bot.dispatcher.stop()
        await studio_retention.dispatcher.stop()
        await squad_jobs.dispatcher.stop()
        await morning_briefing.dispatcher.stop()
        await orca_runs.dispatcher.stop()
        await aurora_heartbeat.dispatcher.stop()
        await uptime_check.dispatcher.stop()
        await weather_sync.dispatcher.stop()
        await agenda_sync.dispatcher.stop()
        await integration_sync.dispatcher.stop()
        await briefing_jobs.dispatcher.stop()


app = FastAPI(title=brand.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(observability.CorrelationIdMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API = "/api"
app.include_router(health.router, prefix=API)
app.include_router(auth.router, prefix=API)
app.include_router(integration_auth.router, prefix=API)
app.include_router(agents.router, prefix=API, dependencies=[Depends(auth_service.require_permission("agents.*"))])
app.include_router(projects.router, prefix=API, dependencies=[Depends(auth_service.require_permission("projects.*"))])
app.include_router(
    local_projects.router, prefix=API, dependencies=[Depends(auth_service.require_permission("automations.*"))]
)
app.include_router(tasks.router, prefix=API, dependencies=[Depends(auth_service.require_permission("tasks.*"))])
app.include_router(briefing.router, prefix=API, dependencies=[Depends(auth_service.require_permission("agents.*"))])
app.include_router(
    briefing.list_router, prefix=API, dependencies=[Depends(auth_service.require_permission("agents.*"))]
)
app.include_router(reports.router, prefix=API, dependencies=[Depends(auth_service.require_permission("reports.*"))])
app.include_router(
    prompts.router, prefix=API, dependencies=[Depends(auth_service.require_permission("code_review.execute"))]
)
app.include_router(tts.router, prefix=API, dependencies=[Depends(auth_service.require_permission("voices.*"))])
app.include_router(stt.router, prefix=API, dependencies=[Depends(auth_service.require_permission("voices.*"))])
app.include_router(stt_remote.router, prefix=API, dependencies=[Depends(auth_service.require_permission("voices.*"))])
app.include_router(
    automations.router, prefix=API, dependencies=[Depends(auth_service.require_permission("automations.*"))]
)
app.include_router(
    tool_shortcuts.router, prefix=API, dependencies=[Depends(auth_service.require_permission("automations.*"))]
)
app.include_router(memories.router, prefix=API, dependencies=[Depends(auth_service.require_permission("memories.*"))])
app.include_router(knowledge.router, prefix=API, dependencies=[Depends(auth_service.require_permission("knowledge.*"))])
app.include_router(
    performance.router, prefix=API, dependencies=[Depends(auth_service.require_permission("performance.view"))]
)
app.include_router(
    ai_providers.router, prefix=API, dependencies=[Depends(auth_service.require_permission("settings.*"))]
)
app.include_router(aurora.router, prefix=API, dependencies=[Depends(auth_service.require_permission("settings.*"))])
app.include_router(
    aurora_agenda.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    aurora_weather.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    aurora_uptime.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    aurora_sino.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    aurora_signals.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
# Os routers abaixo já exigem integrations.read internamente.
app.include_router(aurora_meetbot.router, prefix=API)
app.include_router(aurora_briefing.router, prefix=API)
app.include_router(aurora_morning.router, prefix=API)  # RBAC por rota (integrations.read / manage), owner da agenda
app.include_router(
    integrations.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    personal.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    radar_ia.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(
    autonomous.router, prefix=API, dependencies=[Depends(auth_service.require_permission("integrations.read"))]
)
app.include_router(aurora_orchestrator.router, prefix=API)  # RBAC por rota (squads.read / squads.manage)
app.include_router(aurora_runs.router, prefix=API)  # RBAC por rota (squads.read)
app.include_router(aurora_session.router, prefix=API)  # RBAC por rota (squads.read / squads.manage)
app.include_router(aurora_studio.router, prefix=API)  # RBAC por rota (squads.read / squads.manage)
app.include_router(aurora_chat.router, prefix=API)  # RBAC por rota (squads.manage / squads.read)
app.include_router(local_agents.router, prefix=API)  # RBAC por rota (automations.*); 503 com a flag desligada
app.include_router(squads.router, prefix=API, dependencies=[Depends(auth_service.require_permission("squads.read"))])
app.include_router(instagram.router, prefix=API, dependencies=[Depends(auth_service.require_permission("agents.*"))])
app.include_router(system.router, prefix=API)


@app.get("/")
async def root() -> dict:
    return {"name": brand.app_name, "docs": "/docs"}
