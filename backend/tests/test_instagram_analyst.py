from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import InstagramResearchPost, InstagramResearchProfile, InstagramResearchWorkspace
from app.services import auth, instagram_analytics

NOW = datetime(2026, 7, 19, 15, 0, tzinfo=timezone.utc)


def workspace() -> InstagramResearchWorkspace:
    return InstagramResearchWorkspace(
        id="workspace-1",
        user_id="user-1",
        niche="IA e desenvolvimento de software",
        own_handle="example_user",
        objectives_json=["grow_followers", "authority"],
        win_signals_json=["shares", "comments", "dms"],
        signal_weights_json={
            "likes": 1,
            "comments": 2,
            "views": 1,
            "saves": 3,
            "shares": 3,
            "dms": 3,
        },
        formats_json=["reel", "carousel", "image"],
        research_frequency="weekly",
        suspected_themes_json=["IA aplicada", "arquitetura de software"],
        collection_method="guided",
        comment_rate_threshold=0.30,
    )


def profile(profile_id: str = "profile-1", handle: str = "referencia") -> InstagramResearchProfile:
    return InstagramResearchProfile(
        id=profile_id,
        workspace_id="workspace-1",
        handle=handle,
        followers=1000,
        active=True,
        is_baseline=False,
    )


def post(
    post_id: str,
    *,
    age_days: int,
    format: str = "reel",
    shares: int | None = 2,
    comments: int | None = 2,
    likes: int | None = 20,
    views: int | None = 500,
    caption: str = "IA aplicada no projeto: veja os bastidores",
) -> InstagramResearchPost:
    return InstagramResearchPost(
        id=post_id,
        workspace_id="workspace-1",
        profile_id="profile-1",
        source_key=post_id,
        published_at=NOW - timedelta(days=age_days),
        format=format,
        caption_excerpt=caption,
        likes=likes,
        comments=comments,
        views=views,
        saves=None,
        shares=shares,
        dms=None,
        followers_at_post=1000,
        source="manual",
    )


def test_score_uses_median_of_same_profile_and_format_and_detects_gate():
    posts = [post(f"regular-{index}", age_days=3 + index) for index in range(6)]
    posts.append(
        post(
            "outlier",
            age_days=3,
            shares=40,
            comments=20,
            likes=20,
            views=1200,
            caption="Comenta IA e eu mando no direct: IA aplicada em produção",
        )
    )
    posts.append(
        post(
            "image-separate-median",
            age_days=3,
            format="image",
            shares=100,
            comments=100,
            views=None,
        )
    )
    report = instagram_analytics.analyze(workspace=workspace(), profiles=[profile()], posts=posts, as_of=NOW)

    outlier = report["top_outliers"][0]
    assert outlier["post_id"] == "outlier"
    assert outlier["median"] == 10.0
    assert outlier["engagement"] == 160.0
    assert outlier["score"] == 16.0
    assert outlier["reach"] == "alto"
    assert outlier["badge"] == "GATE"
    assert report["formats"]["winner"]["format"] == "reel"


def test_immature_missing_and_low_confidence_are_transparent():
    mature = post("mature", age_days=3, shares=None, comments=None, likes=None, views=50)
    immature = post("immature", age_days=1)
    empty_profile = profile("profile-2", "sem_posts")
    report = instagram_analytics.analyze(
        workspace=workspace(),
        profiles=[profile(), empty_profile],
        posts=[mature, immature],
        as_of=NOW,
    )

    assert report["meta"]["selected_posts"] == 2
    assert report["meta"]["mature_posts"] == 1
    assert {alert["type"] for alert in report["alerts"]} >= {
        "handles_without_posts",
        "low_confidence",
        "immature_posts",
        "missing_data",
    }
    assert report["top_outliers"] == []


def test_high_comment_rate_without_cta_is_controversy():
    posts = [post(f"base-{index}", age_days=3 + index) for index in range(6)]
    posts.append(
        post(
            "controversy",
            age_days=3,
            shares=30,
            comments=50,
            likes=20,
            caption="React deveria desaparecer hoje",
        )
    )
    report = instagram_analytics.analyze(workspace=workspace(), profiles=[profile()], posts=posts, as_of=NOW)
    row = next(row for row in report["top_outliers"] if row["post_id"] == "controversy")
    assert row["badge"] == "POLÊMICA"


def test_deltas_compare_with_previous_round():
    first_posts = [post(f"first-{index}", age_days=3 + index) for index in range(6)]
    first = instagram_analytics.analyze(workspace=workspace(), profiles=[profile()], posts=first_posts, as_of=NOW)
    second_posts = first_posts + [post("new-outlier", age_days=3, shares=60, comments=30, views=1400)]
    second = instagram_analytics.analyze(
        workspace=workspace(),
        profiles=[profile()],
        posts=second_posts,
        previous_report=first,
        as_of=NOW,
    )
    assert second["deltas"]["available"] is True
    assert any(row["post_id"] == "new-outlier" for row in second["deltas"]["new_outliers"])


def test_source_key_prefers_external_identifier_and_is_stable():
    one = instagram_analytics.source_key(
        handle="example",
        published_at=NOW,
        format="reel",
        caption="um",
        link=None,
        external_id="abc",
    )
    two = instagram_analytics.source_key(
        handle="example",
        published_at=NOW - timedelta(days=2),
        format="image",
        caption="outro",
        link="https://instagram.com/p/different",
        external_id="abc",
    )
    assert one == two


def test_selection_keeps_all_posts_from_last_week_when_more_than_twelve():
    recent = [post(f"recent-{index}", age_days=3) for index in range(15)]
    older = [post(f"older-{index}", age_days=8 + index) for index in range(4)]

    report = instagram_analytics.analyze(workspace=workspace(), profiles=[profile()], posts=recent + older, as_of=NOW)

    assert report["meta"]["selected_posts"] == 15
    assert report["meta"]["mature_posts"] == 15


def workspace_payload() -> dict:
    references = [
        {
            "handle": f"reference_{index}",
            "display_name": f"Referência {index}",
            "followers": 1000 + index,
        }
        for index in range(1, 6)
    ]
    return {
        "niche": "IA e desenvolvimento de software",
        "sub_niche": None,
        "own_handle": "example_user",
        "objectives": ["grow_followers", "authority"],
        "win_signals": ["shares", "comments", "dms"],
        "signal_weights": {
            "likes": 1,
            "comments": 2,
            "views": 1,
            "saves": 3,
            "shares": 3,
            "dms": 3,
        },
        "formats": ["reel", "carousel", "image"],
        "research_frequency": "weekly",
        "suspected_themes": [],
        "collection_method": "guided",
        "comment_rate_threshold": 0.3,
        "references": references,
    }


@pytest.mark.asyncio
async def test_workspace_import_dedup_and_analysis_api(client):
    assert (await client.get("/api/instagram/workspace")).json() is None
    response = await client.put("/api/instagram/workspace", json=workspace_payload())
    assert response.status_code == 200, response.text
    assert len(response.json()["profiles"]) == 6

    posts = [
        {
            "handle": "reference_1",
            "published_at": (datetime.now(timezone.utc) - timedelta(days=3 + index)).isoformat(),
            "format": "reel",
            "caption_excerpt": "Comenta IA para receber o exemplo\nlinha que deve ser descartada",
            "likes": 20,
            "comments": 10 if index == 0 else 2,
            "views": 1200 if index == 0 else 300,
            "shares": 30 if index == 0 else 2,
            "followers": 1001,
            "external_id": f"post-{index}",
        }
        for index in range(7)
    ]
    imported = await client.post("/api/instagram/posts/import", json={"source": "json", "posts": posts})
    assert imported.status_code == 200, imported.text
    assert imported.json()["imported"] == 7

    repeated = await client.post("/api/instagram/posts/import", json={"source": "json", "posts": posts})
    assert repeated.status_code == 200
    assert repeated.json()["imported"] == 0
    assert repeated.json()["updated"] == 7

    listed = await client.get("/api/instagram/posts")
    assert listed.status_code == 200
    assert len(listed.json()) == 7
    assert "linha que deve ser descartada" not in listed.json()[0]["caption_excerpt"]

    analysis = await client.post("/api/instagram/analyses")
    assert analysis.status_code == 201, analysis.text
    body = analysis.json()
    assert body["post_count"] == 7
    assert body["mature_post_count"] == 7
    assert "top_outliers" in body["report"]
    detail = await client.get(f"/api/instagram/analyses/{body['id']}")
    assert detail.status_code == 200


@pytest.mark.asyncio
async def test_import_rejects_handle_outside_workspace(client):
    await client.put("/api/instagram/workspace", json=workspace_payload())
    response = await client.post(
        "/api/instagram/posts/import",
        json={
            "source": "manual",
            "posts": [
                {
                    "handle": "unknown",
                    "published_at": (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(),
                    "format": "image",
                }
            ],
        },
    )
    assert response.status_code == 422
    assert "fora do workspace" in response.json()["detail"]


@pytest.mark.asyncio
async def test_workspace_and_reports_are_isolated_between_users(client, session_factory):
    owner_workspace = await client.put("/api/instagram/workspace", json=workspace_payload())
    assert owner_workspace.status_code == 200
    owner_workspace_id = owner_workspace.json()["id"]

    async with session_factory() as session:
        other = await auth.create_owner(
            session,
            "instagram-reader@example.com",
            "another-strong-password",
            "Instagram Reader",
        )
        other_token = auth.create_access_token(other, await auth.user_permissions(session, other.id))

    client.headers["Authorization"] = f"Bearer {other_token}"
    assert (await client.get("/api/instagram/workspace")).json() is None
    assert (await client.get("/api/instagram/posts")).json() == []
    assert (await client.get("/api/instagram/analyses")).json() == []

    other_workspace = await client.put("/api/instagram/workspace", json=workspace_payload())
    assert other_workspace.status_code == 200
    assert other_workspace.json()["id"] != owner_workspace_id
