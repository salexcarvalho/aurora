from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_session
from app.models import (
    InstagramAnalysisRun,
    InstagramResearchPost,
    InstagramResearchProfile,
    InstagramResearchWorkspace,
    User,
)
from app.schemas.instagram import (
    InstagramAnalysisOut,
    InstagramAnalysisSummaryOut,
    InstagramPostImportOut,
    InstagramPostImportRequest,
    InstagramPostOut,
    InstagramWorkspaceOut,
    InstagramWorkspaceUpsert,
)
from app.services import auth, instagram_analytics, instagram_references

router = APIRouter(prefix="/instagram", tags=["instagram-analyst"])


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def _workspace(session: AsyncSession, user_id: str, *, profiles: bool = False):
    query = select(InstagramResearchWorkspace).where(InstagramResearchWorkspace.user_id == user_id)
    if profiles:
        query = query.options(selectinload(InstagramResearchWorkspace.profiles))
    return (await session.execute(query)).scalar_one_or_none()


async def _workspace_out(session: AsyncSession, workspace: InstagramResearchWorkspace) -> InstagramWorkspaceOut:
    profiles = (
        (
            await session.execute(
                select(InstagramResearchProfile)
                .where(InstagramResearchProfile.workspace_id == workspace.id)
                .order_by(
                    InstagramResearchProfile.is_baseline.desc(),
                    InstagramResearchProfile.handle,
                )
            )
        )
        .scalars()
        .all()
    )
    posts_count = await session.scalar(
        select(func.count(InstagramResearchPost.id)).where(InstagramResearchPost.workspace_id == workspace.id)
    )
    analyses_count = await session.scalar(
        select(func.count(InstagramAnalysisRun.id)).where(InstagramAnalysisRun.workspace_id == workspace.id)
    )
    return InstagramWorkspaceOut(
        id=workspace.id,
        niche=workspace.niche,
        sub_niche=workspace.sub_niche,
        own_handle=workspace.own_handle,
        objectives=list(workspace.objectives_json or []),
        win_signals=list(workspace.win_signals_json or []),
        signal_weights=dict(workspace.signal_weights_json or {}),
        formats=list(workspace.formats_json or []),
        research_frequency=workspace.research_frequency,
        suspected_themes=list(workspace.suspected_themes_json or []),
        collection_method=workspace.collection_method,
        comment_rate_threshold=workspace.comment_rate_threshold,
        profiles=profiles,
        posts_count=posts_count or 0,
        analyses_count=analyses_count or 0,
        updated_at=workspace.updated_at,
    )


@router.get("/reference-candidates", response_model=list[dict])
async def reference_candidates():
    try:
        return instagram_references.list_candidates()
    except instagram_references.InstagramReferenceCatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/workspace", response_model=InstagramWorkspaceOut | None)
async def get_workspace(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id)
    return await _workspace_out(session, workspace) if workspace else None


@router.put("/workspace", response_model=InstagramWorkspaceOut)
async def upsert_workspace(
    body: InstagramWorkspaceUpsert,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id, profiles=True)
    created = workspace is None
    if workspace is None:
        workspace = InstagramResearchWorkspace(user_id=user.id, niche=body.niche, own_handle=body.own_handle)
        session.add(workspace)
        await session.flush()
        current_profiles: dict[str, InstagramResearchProfile] = {}
    else:
        current_profiles = {profile.handle: profile for profile in workspace.profiles}

    workspace.niche = body.niche
    workspace.sub_niche = body.sub_niche
    workspace.own_handle = body.own_handle
    workspace.objectives_json = list(body.objectives)
    workspace.win_signals_json = list(body.win_signals)
    workspace.signal_weights_json = dict(body.signal_weights)
    workspace.formats_json = list(body.formats)
    workspace.research_frequency = body.research_frequency
    workspace.suspected_themes_json = list(body.suspected_themes)
    workspace.collection_method = body.collection_method
    workspace.comment_rate_threshold = body.comment_rate_threshold

    desired = {body.own_handle}
    baseline = current_profiles.get(body.own_handle)
    if baseline is None:
        baseline = InstagramResearchProfile(workspace_id=workspace.id, handle=body.own_handle, is_baseline=True)
        session.add(baseline)
    baseline.is_baseline = True
    baseline.active = True

    for reference in body.references:
        desired.add(reference.handle)
        profile = current_profiles.get(reference.handle)
        if profile is None:
            profile = InstagramResearchProfile(workspace_id=workspace.id, handle=reference.handle)
            session.add(profile)
        profile.display_name = reference.display_name
        profile.followers = reference.followers
        profile.followers_source_url = reference.followers_source_url
        profile.followers_observed_at = reference.followers_observed_at
        profile.is_baseline = False
        profile.active = True

    for handle, profile in current_profiles.items():
        if handle not in desired:
            profile.active = False
            profile.is_baseline = False
    await session.commit()
    await session.refresh(workspace)
    await auth.audit(
        session,
        "instagram.workspace.created" if created else "instagram.workspace.updated",
        user,
        workspace.id,
        metadata={"references": len(body.references), "formats": list(body.formats)},
    )
    return await _workspace_out(session, workspace)


@router.post("/posts/import", response_model=InstagramPostImportOut)
async def import_posts(
    body: InstagramPostImportRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id)
    if not workspace:
        raise HTTPException(status_code=409, detail="Conclua a entrevista antes de importar posts.")
    profiles = (
        (
            await session.execute(
                select(InstagramResearchProfile).where(
                    InstagramResearchProfile.workspace_id == workspace.id,
                    InstagramResearchProfile.active.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    by_handle = {profile.handle: profile for profile in profiles}
    unknown = sorted({item.handle for item in body.posts if item.handle not in by_handle})
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Handles fora do workspace: {', '.join('@' + handle for handle in unknown)}.",
        )

    incoming: list[tuple[object, InstagramResearchProfile, str]] = []
    for item in body.posts:
        profile = by_handle[item.handle]
        key = instagram_analytics.source_key(
            handle=item.handle,
            published_at=item.published_at,
            format=item.format,
            caption=item.caption_excerpt,
            link=item.link,
            external_id=item.external_id,
        )
        incoming.append((item, profile, key))
    existing_rows = (
        (
            await session.execute(
                select(InstagramResearchPost).where(
                    InstagramResearchPost.workspace_id == workspace.id,
                    InstagramResearchPost.source_key.in_({key for _, _, key in incoming}),
                )
            )
        )
        .scalars()
        .all()
    )
    existing = {(post.profile_id, post.source_key): post for post in existing_rows}

    imported = updated = 0
    profiles_updated: set[str] = set()
    for item, profile, key in incoming:
        post = existing.get((profile.id, key))
        if post is None:
            post = InstagramResearchPost(
                workspace_id=workspace.id,
                profile_id=profile.id,
                source_key=key,
            )
            session.add(post)
            imported += 1
        else:
            updated += 1
        post.external_id = item.external_id
        post.published_at = _utc(item.published_at)
        post.format = item.format
        post.caption_excerpt = item.caption_excerpt
        post.likes = item.likes
        post.comments = item.comments
        post.views = item.views
        post.saves = item.saves
        post.shares = item.shares
        post.dms = item.dms
        post.followers_at_post = item.followers
        post.link = item.link
        post.source = body.source
        if item.followers is not None:
            profile.followers = item.followers
            profile.followers_observed_at = datetime.now(timezone.utc)
            profiles_updated.add(profile.id)
    await session.commit()
    await auth.audit(
        session,
        "instagram.posts.imported",
        user,
        workspace.id,
        metadata={
            "source": body.source,
            "received": len(body.posts),
            "imported": imported,
            "updated": updated,
        },
    )
    return InstagramPostImportOut(
        imported=imported,
        updated=updated,
        profiles_updated=len(profiles_updated),
        total_received=len(body.posts),
    )


@router.get("/posts", response_model=list[InstagramPostOut])
async def list_posts(
    handle: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id)
    if not workspace:
        return []
    query = (
        select(InstagramResearchPost, InstagramResearchProfile)
        .join(InstagramResearchProfile)
        .where(InstagramResearchPost.workspace_id == workspace.id)
        .order_by(InstagramResearchPost.published_at.desc())
        .limit(limit)
    )
    if handle:
        query = query.where(InstagramResearchProfile.handle == handle.lower().lstrip("@"))
    now = datetime.now(timezone.utc)
    rows = (await session.execute(query)).all()
    return [
        InstagramPostOut(
            id=post.id,
            profile_id=post.profile_id,
            handle=profile.handle,
            published_at=post.published_at,
            format=post.format,
            caption_excerpt=post.caption_excerpt,
            likes=post.likes,
            comments=post.comments,
            views=post.views,
            saves=post.saves,
            shares=post.shares,
            dms=post.dms,
            followers=(post.followers_at_post if post.followers_at_post is not None else profile.followers),
            link=post.link,
            source=post.source,
            immature=now - _utc(post.published_at) < instagram_analytics.IMMATURE_AGE,
        )
        for post, profile in rows
    ]


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(
    post_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id)
    post = await session.get(InstagramResearchPost, post_id)
    if not workspace or not post or post.workspace_id != workspace.id:
        raise HTTPException(status_code=404, detail="Post importado não encontrado.")
    await session.execute(delete(InstagramResearchPost).where(InstagramResearchPost.id == post.id))
    await session.commit()
    await auth.audit(session, "instagram.post.deleted", user, post_id)


@router.post("/analyses", response_model=InstagramAnalysisOut, status_code=status.HTTP_201_CREATED)
async def run_analysis(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    workspace = await _workspace(session, user.id)
    if not workspace:
        raise HTTPException(status_code=409, detail="Conclua a entrevista antes da análise.")
    profiles = (
        (
            await session.execute(
                select(InstagramResearchProfile).where(InstagramResearchProfile.workspace_id == workspace.id)
            )
        )
        .scalars()
        .all()
    )
    posts = (
        (
            await session.execute(
                select(InstagramResearchPost)
                .where(InstagramResearchPost.workspace_id == workspace.id)
                .order_by(InstagramResearchPost.published_at.desc())
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )
    previous = (
        await session.execute(
            select(InstagramAnalysisRun)
            .where(InstagramAnalysisRun.workspace_id == workspace.id)
            .order_by(InstagramAnalysisRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    report = instagram_analytics.analyze(
        workspace=workspace,
        profiles=profiles,
        posts=posts,
        previous_report=previous.report_json if previous else None,
        as_of=now,
    )
    markdown = instagram_analytics.render_markdown(workspace, report)
    period_start = report["meta"]["period_start"]
    run = InstagramAnalysisRun(
        workspace_id=workspace.id,
        user_id=user.id,
        period_start=datetime.fromisoformat(period_start) if period_start else None,
        period_end=now,
        post_count=report["meta"]["selected_posts"],
        mature_post_count=report["meta"]["mature_posts"],
        report_json=report,
        report_markdown=markdown,
        engine_version=instagram_analytics.ENGINE_VERSION,
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    await auth.audit(
        session,
        "instagram.analysis.completed",
        user,
        run.id,
        metadata={"posts": run.post_count, "mature_posts": run.mature_post_count},
    )
    return InstagramAnalysisOut(
        id=run.id,
        period_start=run.period_start,
        period_end=run.period_end,
        post_count=run.post_count,
        mature_post_count=run.mature_post_count,
        engine_version=run.engine_version,
        created_at=run.created_at,
        report=run.report_json,
        markdown=run.report_markdown,
    )


@router.get("/analyses", response_model=list[InstagramAnalysisSummaryOut])
async def list_analyses(
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    rows = (
        (
            await session.execute(
                select(InstagramAnalysisRun)
                .where(InstagramAnalysisRun.user_id == user.id)
                .order_by(InstagramAnalysisRun.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return rows


@router.get("/analyses/{analysis_id}", response_model=InstagramAnalysisOut)
async def get_analysis(
    analysis_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    run = await session.get(InstagramAnalysisRun, analysis_id)
    if not run or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Rodada de análise não encontrada.")
    return InstagramAnalysisOut(
        id=run.id,
        period_start=run.period_start,
        period_end=run.period_end,
        post_count=run.post_count,
        mature_post_count=run.mature_post_count,
        engine_version=run.engine_version,
        created_at=run.created_at,
        report=run.report_json,
        markdown=run.report_markdown,
    )
