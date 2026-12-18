"""OAuth e conectores read-only para Google e Microsoft Graph."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from email.utils import parseaddr, parsedate_to_datetime
from typing import Protocol
from urllib.parse import quote, urlencode

import httpx

from app.config import get_settings

_settings = get_settings()

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_PROFILE_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
IDENTITY_SCOPES = ("openid", "email", "profile")
MICROSOFT_IDENTITY_SCOPES = ("openid", "profile", "email", "offline_access", "User.Read")
MICROSOFT_MAIL_SCOPE = "Mail.Read"
MICROSOFT_CALENDAR_SCOPE = "Calendars.Read"
MICROSOFT_SCOPES = (*MICROSOFT_IDENTITY_SCOPES, MICROSOFT_MAIL_SCOPE)


class IntegrationProviderError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message
        self.retryable = retryable
        self.status_code = status_code


@dataclass(frozen=True)
class OAuthProfile:
    external_id: str
    email: str
    display_name: str


@dataclass(frozen=True)
class OAuthTokenBundle:
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scopes: list[str]
    token_type: str = "Bearer"

    def as_dict(self) -> dict:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat(),
            "scopes": self.scopes,
            "token_type": self.token_type,
        }

    @classmethod
    def from_dict(cls, value: dict) -> "OAuthTokenBundle":
        expires = datetime.fromisoformat(str(value["expires_at"]))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return cls(
            access_token=str(value["access_token"]),
            refresh_token=str(value["refresh_token"]) if value.get("refresh_token") else None,
            expires_at=expires,
            scopes=[str(item) for item in value.get("scopes", [])],
            token_type=str(value.get("token_type") or "Bearer"),
        )


@dataclass(frozen=True)
class EmailRecord:
    provider_message_id: str
    internet_message_id: str | None
    sender_name: str
    sender_address: str
    subject: str
    received_at: datetime
    snippet: str
    is_read: bool


@dataclass(frozen=True)
class CalendarRecord:
    provider_event_id: str
    calendar_id: str
    calendar_name: str
    calendar_color: str
    title: str
    location: str | None
    starts_at: datetime
    ends_at: datetime
    all_day: bool
    status: str
    web_url: str | None


class EmailConnector(Protocol):
    async def list_messages(self, access_token: str, *, limit: int) -> list[EmailRecord]: ...


class CalendarConnector(Protocol):
    async def list_events(
        self,
        access_token: str,
        *,
        start: datetime,
        end: datetime,
        timezone_name: str,
    ) -> list[CalendarRecord]: ...


def new_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expires(data: dict) -> datetime:
    try:
        seconds = max(60, int(data.get("expires_in", 3600)))
    except (TypeError, ValueError):
        seconds = 3600
    return _now() + timedelta(seconds=seconds)


def _scopes(data: dict, fallback: list[str]) -> list[str]:
    raw = data.get("scope")
    return str(raw).split() if raw else fallback


async def _json_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params=None,
    data=None,
) -> dict:
    try:
        async with httpx.AsyncClient(timeout=_settings.integration_request_timeout_seconds) as client:
            response = await client.request(method, url, headers=headers, params=params, data=data)
    except httpx.TimeoutException as exc:
        raise IntegrationProviderError("timeout", "O provedor demorou demais para responder.", retryable=True) from exc
    except httpx.RequestError as exc:
        raise IntegrationProviderError("connection", "Não foi possível conectar ao provedor.", retryable=True) from exc
    if response.status_code >= 400:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        raw_error = payload.get("error")
        detail = payload.get("error_description") or (
            raw_error.get("message") if isinstance(raw_error, dict) else raw_error
        )
        provider_code = str(raw_error.get("code") if isinstance(raw_error, dict) else raw_error or "")
        if provider_code in {"invalid_grant", "interaction_required", "login_required"}:
            code, message = "reauth_required", "A autorização expirou; conecte a conta novamente."
        elif provider_code in {"consent_required", "authorization_request_denied"}:
            code, message = "consent_required", "O provedor exige novo consentimento para esta conta."
        elif response.status_code == 401:
            code, message = "reauth_required", "A autorização expirou; conecte a conta novamente."
        elif response.status_code == 403:
            code, message = "consent_required", "O provedor negou a permissão solicitada."
        elif response.status_code == 429:
            code, message = "rate_limited", "Limite temporário do provedor atingido."
        else:
            code, message = "provider_error", "O provedor não conseguiu concluir a solicitação."
        raise IntegrationProviderError(
            code,
            message if not detail else f"{message} ({str(detail)[:180]})",
            retryable=response.status_code >= 429,
            status_code=response.status_code,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise IntegrationProviderError("invalid_response", "O provedor retornou uma resposta inválida.") from exc
    if not isinstance(payload, dict):
        raise IntegrationProviderError("invalid_response", "O provedor retornou uma resposta inválida.")
    return payload


class GoogleOAuthConnector:
    provider = "google"

    def configured(self) -> bool:
        return bool(_settings.google_client_id and _settings.google_client_secret and _settings.google_redirect_uri)

    def scopes_for(self, capability: str) -> list[str]:
        scopes = list(IDENTITY_SCOPES)
        if capability in {"mail", "both"}:
            scopes.append(GOOGLE_GMAIL_SCOPE)
        if capability in {"calendar", "both"}:
            scopes.append(GOOGLE_CALENDAR_SCOPE)
        return scopes

    def authorization_url(self, *, state: str, challenge: str, redirect_uri: str, capability: str) -> str:
        params = {
            "client_id": _settings.google_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.scopes_for(capability)),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent select_account",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str, capability: str) -> OAuthTokenBundle:
        payload = await _json_request(
            "POST",
            GOOGLE_TOKEN_URL,
            data={
                "client_id": _settings.google_client_id,
                "client_secret": _settings.google_client_secret,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        return self._bundle(payload, self.scopes_for(capability))

    async def refresh(self, refresh_token: str, scopes: list[str]) -> OAuthTokenBundle:
        payload = await _json_request(
            "POST",
            GOOGLE_TOKEN_URL,
            data={
                "client_id": _settings.google_client_id,
                "client_secret": _settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        bundle = self._bundle(payload, scopes)
        return OAuthTokenBundle(bundle.access_token, refresh_token, bundle.expires_at, bundle.scopes, bundle.token_type)

    @staticmethod
    def _bundle(payload: dict, fallback_scopes: list[str]) -> OAuthTokenBundle:
        token = str(payload.get("access_token") or "")
        if not token:
            raise IntegrationProviderError("invalid_response", "O Google não retornou um token de acesso.")
        return OAuthTokenBundle(
            token,
            str(payload["refresh_token"]) if payload.get("refresh_token") else None,
            _expires(payload),
            _scopes(payload, fallback_scopes),
            str(payload.get("token_type") or "Bearer"),
        )

    async def profile(self, access_token: str) -> OAuthProfile:
        data = await _json_request("GET", GOOGLE_PROFILE_URL, headers={"Authorization": f"Bearer {access_token}"})
        email = str(data.get("email") or "").strip().lower()
        external_id = str(data.get("sub") or email)
        if not email or not external_id:
            raise IntegrationProviderError("invalid_response", "O Google não informou a conta conectada.")
        return OAuthProfile(external_id, email, str(data.get("name") or email))


class MicrosoftOAuthConnector:
    provider = "microsoft"

    @property
    def token_url(self) -> str:
        tenant = quote(_settings.microsoft_tenant.strip() or "common", safe="")
        return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"

    def configured(self) -> bool:
        return bool(
            _settings.microsoft_client_id and _settings.microsoft_client_secret and _settings.microsoft_redirect_uri
        )

    def scopes_for(self, capability: str) -> list[str]:
        if capability not in {"mail", "calendar", "both"}:
            raise IntegrationProviderError("unsupported_capability", "Capacidade Microsoft não suportada.")
        scopes = list(MICROSOFT_IDENTITY_SCOPES)
        if capability in {"mail", "both"}:
            scopes.append(MICROSOFT_MAIL_SCOPE)
        if capability in {"calendar", "both"}:
            scopes.append(MICROSOFT_CALENDAR_SCOPE)
        return scopes

    def authorization_url(self, *, state: str, challenge: str, redirect_uri: str, capability: str) -> str:
        tenant = quote(_settings.microsoft_tenant.strip() or "common", safe="")
        params = {
            "client_id": _settings.microsoft_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "response_mode": "query",
            "scope": " ".join(self.scopes_for(capability)),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urlencode(params)}"

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str, capability: str) -> OAuthTokenBundle:
        payload = await _json_request(
            "POST",
            self.token_url,
            data={
                "client_id": _settings.microsoft_client_id,
                "client_secret": _settings.microsoft_client_secret,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "scope": " ".join(self.scopes_for(capability)),
            },
        )
        return self._bundle(payload, self.scopes_for(capability))

    async def refresh(self, refresh_token: str, scopes: list[str]) -> OAuthTokenBundle:
        payload = await _json_request(
            "POST",
            self.token_url,
            data={
                "client_id": _settings.microsoft_client_id,
                "client_secret": _settings.microsoft_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "scope": " ".join(scopes or MICROSOFT_SCOPES),
            },
        )
        bundle = self._bundle(payload, scopes or list(MICROSOFT_SCOPES))
        return OAuthTokenBundle(
            bundle.access_token,
            bundle.refresh_token or refresh_token,
            bundle.expires_at,
            bundle.scopes,
            bundle.token_type,
        )

    @staticmethod
    def _bundle(payload: dict, fallback_scopes: list[str]) -> OAuthTokenBundle:
        token = str(payload.get("access_token") or "")
        if not token:
            raise IntegrationProviderError("invalid_response", "A Microsoft não retornou um token de acesso.")
        return OAuthTokenBundle(
            token,
            str(payload["refresh_token"]) if payload.get("refresh_token") else None,
            _expires(payload),
            _scopes(payload, fallback_scopes),
            str(payload.get("token_type") or "Bearer"),
        )

    async def profile(self, access_token: str) -> OAuthProfile:
        data = await _json_request(
            "GET",
            "https://graph.microsoft.com/v1.0/me",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"$select": "id,displayName,mail,userPrincipalName"},
        )
        email = str(data.get("mail") or data.get("userPrincipalName") or "").strip().lower()
        external_id = str(data.get("id") or "")
        if not email or not external_id:
            raise IntegrationProviderError("invalid_response", "A Microsoft não informou a conta conectada.")
        return OAuthProfile(external_id, email, str(data.get("displayName") or email))


class GmailConnector:
    async def list_messages(self, access_token: str, *, limit: int) -> list[EmailRecord]:
        headers = {"Authorization": f"Bearer {access_token}"}
        listing = await _json_request(
            "GET",
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers=headers,
            params={"maxResults": min(max(1, limit), 50), "labelIds": "INBOX"},
        )
        ids = [str(item.get("id")) for item in listing.get("messages", []) if item.get("id")]
        semaphore = asyncio.Semaphore(4)

        async def fetch(message_id: str) -> EmailRecord | None:
            async with semaphore:
                data = await _json_request(
                    "GET",
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{quote(message_id, safe='')}",
                    headers=headers,
                    params=[
                        ("format", "metadata"),
                        ("metadataHeaders", "From"),
                        ("metadataHeaders", "Subject"),
                        ("metadataHeaders", "Date"),
                        ("metadataHeaders", "Message-ID"),
                    ],
                )
            metadata = {
                str(item.get("name", "")).lower(): str(item.get("value", ""))
                for item in data.get("payload", {}).get("headers", [])
            }
            name, address = parseaddr(metadata.get("from", ""))
            received = _gmail_date(metadata.get("date"), data.get("internalDate"))
            return EmailRecord(
                provider_message_id=message_id,
                internet_message_id=metadata.get("message-id") or None,
                sender_name=name[:320],
                sender_address=address[:320],
                subject=metadata.get("subject", "(sem assunto)")[:1000],
                received_at=received,
                snippet=_clean_snippet(str(data.get("snippet") or "")),
                is_read="UNREAD" not in data.get("labelIds", []),
            )

        records = await asyncio.gather(*(fetch(message_id) for message_id in ids))
        return [record for record in records if record is not None]


class MicrosoftGraphMailConnector:
    async def list_messages(self, access_token: str, *, limit: int) -> list[EmailRecord]:
        data = await _json_request(
            "GET",
            "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Prefer": 'outlook.body-content-type="text"',
            },
            params={
                "$top": min(max(1, limit), 50),
                "$select": "id,internetMessageId,from,subject,receivedDateTime,bodyPreview,isRead",
                "$orderby": "receivedDateTime desc",
            },
        )
        records: list[EmailRecord] = []
        for item in data.get("value", []):
            sender = item.get("from", {}).get("emailAddress", {})
            records.append(
                EmailRecord(
                    provider_message_id=str(item.get("id") or ""),
                    internet_message_id=str(item.get("internetMessageId")) if item.get("internetMessageId") else None,
                    sender_name=str(sender.get("name") or "")[:320],
                    sender_address=str(sender.get("address") or "")[:320],
                    subject=str(item.get("subject") or "(sem assunto)")[:1000],
                    received_at=_iso_datetime(item.get("receivedDateTime")),
                    snippet=_clean_snippet(str(item.get("bodyPreview") or "")),
                    is_read=bool(item.get("isRead")),
                )
            )
        return [record for record in records if record.provider_message_id]


class GoogleCalendarConnector:
    async def list_events(
        self,
        access_token: str,
        *,
        start: datetime,
        end: datetime,
        timezone_name: str,
    ) -> list[CalendarRecord]:
        headers = {"Authorization": f"Bearer {access_token}"}
        calendars = await _json_request(
            "GET",
            "https://www.googleapis.com/calendar/v3/users/me/calendarList",
            headers=headers,
            params={"maxResults": 100, "showHidden": "false"},
        )
        selected = [item for item in calendars.get("items", []) if item.get("selected") or item.get("primary")]
        selected = selected[:20]
        records: list[CalendarRecord] = []
        for calendar in selected:
            calendar_id = str(calendar.get("id") or "")
            if not calendar_id:
                continue
            payload = await _json_request(
                "GET",
                f"https://www.googleapis.com/calendar/v3/calendars/{quote(calendar_id, safe='')}/events",
                headers=headers,
                params={
                    "timeMin": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "timeMax": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": 250,
                    "timeZone": timezone_name,
                },
            )
            for item in payload.get("items", []):
                if item.get("status") == "cancelled":
                    continue
                starts_at, all_day = _calendar_datetime(item.get("start", {}))
                ends_at, _ = _calendar_datetime(item.get("end", {}))
                records.append(
                    CalendarRecord(
                        provider_event_id=str(item.get("id") or ""),
                        calendar_id=calendar_id,
                        calendar_name=str(calendar.get("summaryOverride") or calendar.get("summary") or "Agenda")[:300],
                        calendar_color=str(calendar.get("backgroundColor") or "#38bdf8")[:20],
                        title=str(item.get("summary") or "Sem título")[:1000],
                        location=str(item.get("location"))[:1000] if item.get("location") else None,
                        starts_at=starts_at,
                        ends_at=max(ends_at, starts_at),
                        all_day=all_day,
                        status=str(item.get("status") or "confirmed")[:40],
                        web_url=str(item.get("htmlLink"))[:1000] if item.get("htmlLink") else None,
                    )
                )
        return [record for record in records if record.provider_event_id]


class MicrosoftGraphCalendarConnector:
    async def list_events(
        self,
        access_token: str,
        *,
        start: datetime,
        end: datetime,
        timezone_name: str,
    ) -> list[CalendarRecord]:
        # O Graph retorna dateTime sem offset em algumas respostas. Forçar UTC
        # torna a normalização determinística; timezone_name continua no
        # contrato para manter a interface comum e permitir evolução futura.
        del timezone_name
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Prefer": 'outlook.timezone="UTC"',
        }
        payload = await _json_request(
            "GET",
            "https://graph.microsoft.com/v1.0/me/calendars",
            headers=headers,
            params={"$top": 20, "$select": "id,name,color,isDefaultCalendar"},
        )
        calendars = [item for item in payload.get("value", []) if item.get("id")][:20]
        records: list[CalendarRecord] = []
        for calendar in calendars:
            calendar_id = str(calendar["id"])
            events = await _json_request(
                "GET",
                f"https://graph.microsoft.com/v1.0/me/calendars/{quote(calendar_id, safe='')}/calendarView",
                headers=headers,
                params={
                    "startDateTime": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "endDateTime": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "$top": 250,
                    "$select": "id,subject,start,end,isAllDay,showAs,isCancelled,webLink,location",
                },
            )
            for item in events.get("value", []):
                if item.get("isCancelled"):
                    continue
                event_id = str(item.get("id") or "")
                if not event_id:
                    continue
                starts_at = _graph_calendar_datetime(item.get("start"))
                ends_at = _graph_calendar_datetime(item.get("end"))
                location = item.get("location") if isinstance(item.get("location"), dict) else {}
                records.append(
                    CalendarRecord(
                        provider_event_id=event_id,
                        calendar_id=calendar_id,
                        calendar_name=str(calendar.get("name") or "Agenda Microsoft")[:300],
                        calendar_color=_microsoft_calendar_color(str(calendar.get("color") or "auto")),
                        title=str(item.get("subject") or "Sem título")[:1000],
                        location=str(location.get("displayName"))[:1000] if location.get("displayName") else None,
                        starts_at=starts_at,
                        ends_at=max(ends_at, starts_at),
                        all_day=bool(item.get("isAllDay")),
                        status=str(item.get("showAs") or "busy")[:40],
                        web_url=str(item.get("webLink"))[:1000] if item.get("webLink") else None,
                    )
                )
        return records


def oauth_connector(provider: str):
    if provider == "google":
        return GoogleOAuthConnector()
    if provider == "microsoft":
        return MicrosoftOAuthConnector()
    raise IntegrationProviderError("unsupported_provider", "Provedor de integração não suportado.")


def email_connector(provider: str) -> EmailConnector:
    if provider == "google":
        return GmailConnector()
    if provider == "microsoft":
        return MicrosoftGraphMailConnector()
    raise IntegrationProviderError("unsupported_provider", "Provedor de e-mail não suportado.")


def calendar_connector(provider: str) -> CalendarConnector:
    if provider == "google":
        return GoogleCalendarConnector()
    if provider == "microsoft":
        return MicrosoftGraphCalendarConnector()
    raise IntegrationProviderError("unsupported_provider", "Provedor de agenda não suportado.")


def _clean_snippet(value: str) -> str:
    return " ".join(value.replace("\x00", " ").split())[:500]


def _iso_datetime(value) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return _now()


def _gmail_date(raw_date: str | None, internal_date) -> datetime:
    if raw_date:
        try:
            parsed = parsedate_to_datetime(raw_date)
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            pass
    try:
        return datetime.fromtimestamp(int(internal_date) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return _now()


def _calendar_datetime(value: dict) -> tuple[datetime, bool]:
    if value.get("dateTime"):
        return _iso_datetime(value["dateTime"]), False
    try:
        parsed_date = date.fromisoformat(str(value.get("date")))
    except ValueError:
        parsed_date = _now().date()
    return datetime.combine(parsed_date, time.min, tzinfo=timezone.utc), True


def _graph_calendar_datetime(value) -> datetime:
    if not isinstance(value, dict):
        return _now()
    return _iso_datetime(value.get("dateTime"))


def _microsoft_calendar_color(value: str) -> str:
    colors = {
        "lightblue": "#38bdf8",
        "lightgreen": "#34d399",
        "lightorange": "#f59e0b",
        "lightpink": "#fb7185",
        "lightteal": "#34d399",
        "lightyellow": "#f59e0b",
        "maxcolor": "#a78bfa",
    }
    return colors.get(value.lower(), "#a78bfa")
