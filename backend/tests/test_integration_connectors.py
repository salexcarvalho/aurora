from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services import integration_connectors as connectors


@pytest.mark.asyncio
async def test_gmail_connector_reads_metadata_without_body(monkeypatch):
    async def fake_request(_method, url, **_kwargs):
        if url.endswith("/messages"):
            return {"messages": [{"id": "gmail-1"}]}
        return {
            "id": "gmail-1",
            "internalDate": "1784044800000",
            "labelIds": ["INBOX", "UNREAD"],
            "snippet": "Trecho curto do e-mail",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Cliente <cliente@example.com>"},
                    {"name": "Subject", "value": "Aprovação pendente"},
                    {"name": "Message-ID", "value": "<internet-id>"},
                ]
            },
        }

    monkeypatch.setattr(connectors, "_json_request", fake_request)
    messages = await connectors.GmailConnector().list_messages("token", limit=20)
    assert len(messages) == 1
    assert messages[0].sender_address == "cliente@example.com"
    assert messages[0].is_read is False
    assert messages[0].snippet == "Trecho curto do e-mail"


@pytest.mark.asyncio
async def test_graph_connector_uses_normalized_contract(monkeypatch):
    async def fake_request(_method, _url, **kwargs):
        assert kwargs["headers"]["Prefer"] == 'outlook.body-content-type="text"'
        return {
            "value": [
                {
                    "id": "graph-1",
                    "internetMessageId": "<graph-internet>",
                    "from": {"emailAddress": {"name": "Microsoft User", "address": "user@outlook.com"}},
                    "subject": "Atualização",
                    "receivedDateTime": "2026-07-14T10:00:00Z",
                    "bodyPreview": "Prévia em texto",
                    "isRead": True,
                }
            ]
        }

    monkeypatch.setattr(connectors, "_json_request", fake_request)
    messages = await connectors.MicrosoftGraphMailConnector().list_messages("token", limit=20)
    assert messages[0].provider_message_id == "graph-1"
    assert messages[0].sender_address == "user@outlook.com"
    assert messages[0].is_read is True


def test_microsoft_scopes_follow_requested_capability():
    connector = connectors.MicrosoftOAuthConnector()
    mail = connector.scopes_for("mail")
    calendar = connector.scopes_for("calendar")
    both = connector.scopes_for("both")
    assert "Mail.Read" in mail and "Calendars.Read" not in mail
    assert "Calendars.Read" in calendar and "Mail.Read" not in calendar
    assert {"Mail.Read", "Calendars.Read"}.issubset(both)


@pytest.mark.asyncio
async def test_graph_calendar_reads_calendar_view_and_normalizes_events(monkeypatch):
    calls = []

    async def fake_request(_method, url, **kwargs):
        calls.append((url, kwargs))
        assert kwargs["headers"]["Prefer"] == 'outlook.timezone="UTC"'
        if url.endswith("/me/calendars"):
            return {"value": [{"id": "work/calendar", "name": "Trabalho", "color": "lightBlue"}]}
        return {
            "value": [
                {
                    "id": "event-1",
                    "subject": "Revisão de arquitetura",
                    "start": {"dateTime": "2026-07-15T13:00:00.0000000", "timeZone": "UTC"},
                    "end": {"dateTime": "2026-07-15T14:00:00.0000000", "timeZone": "UTC"},
                    "isAllDay": False,
                    "showAs": "busy",
                    "isCancelled": False,
                    "webLink": "https://outlook.office.com/calendar/item/1",
                    "location": {"displayName": "Sala 2"},
                }
            ]
        }

    monkeypatch.setattr(connectors, "_json_request", fake_request)
    records = await connectors.MicrosoftGraphCalendarConnector().list_events(
        "token",
        start=datetime(2026, 7, 15, tzinfo=timezone.utc),
        end=datetime(2026, 7, 22, tzinfo=timezone.utc),
        timezone_name="America/Sao_Paulo",
    )
    assert len(records) == 1
    assert records[0].calendar_name == "Trabalho"
    assert records[0].title == "Revisão de arquitetura"
    assert records[0].location == "Sala 2"
    assert records[0].starts_at.tzinfo == timezone.utc
    assert "/work%2Fcalendar/calendarView" in calls[1][0]
    assert calls[1][1]["params"]["startDateTime"].endswith("Z")


@pytest.mark.asyncio
async def test_google_calendar_merges_selected_calendars(monkeypatch):
    async def fake_request(_method, url, **_kwargs):
        if url.endswith("calendarList"):
            return {
                "items": [
                    {"id": "primary", "summary": "Pessoal", "primary": True, "backgroundColor": "#38bdf8"},
                    {"id": "work", "summary": "Trabalho", "selected": True, "backgroundColor": "#a78bfa"},
                ]
            }
        calendar_id = "work" if "/work/" in url else "primary"
        return {
            "items": [
                {
                    "id": f"event-{calendar_id}",
                    "summary": f"Evento {calendar_id}",
                    "status": "confirmed",
                    "start": {"dateTime": "2026-07-15T10:00:00-03:00"},
                    "end": {"dateTime": "2026-07-15T11:00:00-03:00"},
                }
            ]
        }

    monkeypatch.setattr(connectors, "_json_request", fake_request)
    records = await connectors.GoogleCalendarConnector().list_events(
        "token",
        start=datetime.now(timezone.utc),
        end=datetime.now(timezone.utc) + timedelta(days=7),
        timezone_name="America/Sao_Paulo",
    )
    assert {record.calendar_name for record in records} == {"Pessoal", "Trabalho"}
