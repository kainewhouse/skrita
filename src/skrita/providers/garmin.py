"""Garmin Connect Personal API: token exchange, activity discovery and original downloads.

Contracts below were observed against a live personal account on 2026-12-08
(see docs/GARMIN.md). The Personal API is pull-only, so new activities are found
by polling.

- Token: POST TOKEN_URL with ``Authorization: ApiKey <key>`` returns a plain-text
  JWT (content type text/plain) valid for about 24 hours.
- List: GET LIST_PATH?start=<offset>&limit=<n>, newest first, JSON array.
  Offsets of 10,000 or more are rejected with HTTP 400.
- Download: GET DOWNLOAD_PATH/<activityId> returns a ZIP containing one file:
  ``<activityId>_ACTIVITY.fit`` for recent activities, or for old uploads a
  TCX/GPX such as ``<activityId>_UNKNOWN.tcx``.
"""

import base64
import io
import json
import time
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import httpx

from skrita.providers.base import Page, RemoteActivity

HOST = "https://personal.connectapi.garmin.com"
TOKEN_URL = HOST + "/personalapitoken-service/personal-api/personal-api-key/token"
LIST_PATH = "/activitylist-service/activities/search/activities"
DOWNLOAD_PATH = "/download-service/files/activity"
DAILY_PATH = "/usersummary-service/v2/dailysummaries"
DAILY_MAX_DAYS = 365
SUPPORTED_SUFFIXES = (".fit", ".tcx", ".gpx")
MAX_OFFSET = 10_000
PAGE_SIZE = 100
# New activities can appear out of start-time order (late watch sync, edits), so
# each incremental scan re-reads this far behind the newest start already seen.
OVERLAP = timedelta(days=3)


class GarminNotConfigured(RuntimeError):
    pass


class GarminAuthError(RuntimeError):
    pass


class GarminRetryableError(RuntimeError):
    def __init__(self, retry_after_seconds: int):
        super().__init__("Garmin temporarily unavailable; retry later")
        self.retry_after_seconds = retry_after_seconds


def _retry_after(response: httpx.Response) -> int:
    value = response.headers.get("Retry-After", "60")
    return max(1, min(86400, int(value))) if value.isdigit() else 60


def _jwt_lifetime(token: str) -> float | None:
    """Seconds until the JWT's exp claim, read without verification (expiry only)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"]) - time.time()
    except (IndexError, KeyError, TypeError, ValueError):
        return None


class PersonalTokenClient:
    """Exchanges the long-lived personal key for short-lived bearer tokens.

    The key comes from a callback so storage stays outside the network client.
    """

    def __init__(self, key: Callable[[], str | None], client: httpx.Client | None = None):
        self._key = key
        self._client = client
        self._token: str | None = None
        self._expires_at = 0.0

    def token(self) -> str:
        if self._token and time.monotonic() < self._expires_at:
            return self._token
        key = self._key()
        if not key:
            raise GarminNotConfigured("Garmin Personal API key is not configured")
        try:
            if self._client is not None:
                response = self._client.post(
                    TOKEN_URL, headers={"Authorization": f"ApiKey {key}"}, follow_redirects=False
                )
            else:
                with httpx.Client(timeout=30, follow_redirects=False) as client:
                    response = client.post(TOKEN_URL, headers={"Authorization": f"ApiKey {key}"})
        except httpx.HTTPError:
            raise GarminRetryableError(60) from None
        if response.status_code in {401, 403}:
            self.invalidate()
            raise GarminAuthError("Garmin key rejected or expired; create a new key")
        if response.status_code == 429 or response.status_code >= 500:
            raise GarminRetryableError(_retry_after(response))
        if not response.is_success:
            raise GarminAuthError(f"Garmin token request failed (HTTP {response.status_code})")
        token, lifetime = self._parse(response)
        self._token = token
        self._expires_at = time.monotonic() + lifetime - 60
        return token

    @staticmethod
    def _parse(response: httpx.Response) -> tuple[str, float]:
        text = response.text.strip()
        if text.startswith("eyJ") and text.count(".") == 2:
            lifetime = _jwt_lifetime(text) or 86400.0
            return text, max(120.0, min(86400.0, lifetime))
        # Tolerate an OAuth-style JSON body in case Garmin changes the format.
        try:
            body = response.json()
            token, lifetime = body["access_token"], float(body["expires_in"])
            if isinstance(token, str) and token and 60 < lifetime <= 86400:
                return token, lifetime
        except (KeyError, TypeError, ValueError):
            pass
        raise GarminAuthError("Unrecognized Garmin token response; adapter needs updating")

    def invalidate(self):
        self._token, self._expires_at = None, 0.0


class GarminProvider:
    """Provider for ``sync_page``.

    ``discover`` walks the newest-first list back to the cursor (an ISO start
    time high-water mark, minus OVERLAP) and returns every activity not yet
    imported. With no cursor it walks the full history (backfill). The new
    cursor is the newest start time seen, so an interrupted run re-discovers
    the same window and skips what was already stored.
    """

    name = "garmin"

    def __init__(
        self,
        tokens: PersonalTokenClient,
        known: Callable[[str], bool],
        account: str = "personal",
        client: httpx.Client | None = None,
        max_file_bytes: int = 100 * 1024 * 1024,
        download_pause_s: float = 0.25,
        on_summary: Callable[[str, dict], None] | None = None,
    ):
        self.on_summary = on_summary
        self.tokens = tokens
        self.known = known
        self.account = account
        self._client = client or httpx.Client(timeout=60, follow_redirects=False)
        self.max_file_bytes = max_file_bytes
        self.download_pause_s = download_pause_s
        self.skipped_manual = 0

    def _get(self, path: str, **params) -> httpx.Response:
        for attempt in range(2):
            try:
                response = self._client.get(
                    HOST + path,
                    params=params or None,
                    headers={"Authorization": f"Bearer {self.tokens.token()}"},
                )
            except httpx.HTTPError:
                raise GarminRetryableError(60) from None
            if response.status_code == 401 and attempt == 0:
                self.tokens.invalidate()  # token expired early; refresh once
                continue
            if response.status_code in {401, 403}:
                raise GarminAuthError("Garmin rejected the request; create a new key")
            if response.status_code == 429 or response.status_code >= 500:
                raise GarminRetryableError(_retry_after(response))
            if not response.is_success:
                raise RuntimeError(f"Garmin request failed (HTTP {response.status_code})")
            return response
        raise GarminAuthError("Garmin rejected the request; create a new key")

    def list_page(self, start: int, limit: int = PAGE_SIZE) -> list[dict]:
        if start >= MAX_OFFSET:
            return []
        body = self._get(LIST_PATH, start=start, limit=limit).json()
        if not isinstance(body, list):
            raise RuntimeError("Unexpected Garmin activity list response")
        return body

    def list_all(
        self,
        on_item: Callable[[dict], None],
        pause_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        interrupted: Callable[[], bool] = lambda: False,
    ) -> bool:
        """Walk the whole activity list, newest first, pausing between pages.

        Returns True only if every page was read: a failure raises, a stop request
        returns False, and so does a list too long for Garmin's offset limit.
        Only list pages are requested.
        """
        start = 0
        while start < MAX_OFFSET:
            if start:
                sleep(pause_s)
            if interrupted():
                return False
            items = self.list_page(start)
            for item in items:
                on_item(item)
            if len(items) < PAGE_SIZE:
                return True
            start += PAGE_SIZE
        return False

    def raw(self, path: str, **params) -> tuple[int, bytes | None]:
        """One unmodified answer as (status, body); a data set may be refused or absent.

        An expired key, rate limit or outage still raises, because it affects
        every request and not just this one.
        """
        for attempt in range(2):
            try:
                response = self._client.get(
                    HOST + path,
                    params=params or None,
                    headers={"Authorization": f"Bearer {self.tokens.token()}"},
                )
            except httpx.HTTPError:
                raise GarminRetryableError(60) from None
            if response.status_code == 401 and attempt == 0:
                self.tokens.invalidate()
                continue
            break
        if response.status_code == 401:
            raise GarminAuthError("Garmin rejected the request; create a new key")
        # A single historical request can repeatedly return 500/504. Let the
        # archive defer just that key, unless Garmin sets a service-wide delay.
        if response.status_code in {429, 503} or (
            response.status_code >= 500 and "Retry-After" in response.headers
        ):
            raise GarminRetryableError(_retry_after(response))
        if response.status_code == 200 and not response.content:
            raise GarminRetryableError(60)
        if not response.is_success or not response.content:
            return response.status_code, None
        try:
            response.json()
        except ValueError:
            raise RuntimeError("Garmin returned a response that is not JSON") from None
        return response.status_code, response.content

    def resting_heart_rates(self, start: date, end: date) -> dict[date, float | None]:
        """Garmin's resting heart rate per calendar day; None when it has no value."""
        result: dict[date, float | None] = {}
        while start <= end:
            stop = min(end, start + timedelta(days=DAILY_MAX_DAYS - 1))
            body = self._get(DAILY_PATH, startDate=start.isoformat(), endDate=stop.isoformat())
            rows = body.json()
            rows = rows.get("data") if isinstance(rows, dict) else None
            if not isinstance(rows, list):
                raise RuntimeError("Unexpected Garmin daily summary response")
            for row in rows:
                value = (row.get("heartRate") or {}).get("restingValue")
                result[date.fromisoformat(row["calendarDate"])] = (
                    float(value) if isinstance(value, (int, float)) else None
                )
            start = stop + timedelta(days=1)
        return result

    @staticmethod
    def started(item: dict) -> datetime | None:
        value = item.get("beginTimestamp")
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, UTC)
        value = item.get("startTimeGMT")
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace(" ", "T")).replace(tzinfo=UTC)
            except ValueError:
                return None
        return None

    def discover(self, cursor: str | None) -> Page:
        stop_before = datetime.fromisoformat(cursor) - OVERLAP if cursor else None
        newest = datetime.fromisoformat(cursor) if cursor else None
        found: list[RemoteActivity] = []
        start, self.skipped_manual = 0, 0
        while True:
            items = self.list_page(start)
            reached_synced = False
            for item in items:
                begun = self.started(item)
                if begun and (newest is None or begun > newest):
                    newest = begun
                if stop_before and begun and begun < stop_before:
                    reached_synced = True
                    break
                if item.get("manualActivity") or item.get("isManualActivity"):
                    self.skipped_manual += 1  # no recorded file to download
                    continue
                external_id = str(item["activityId"])
                if self.on_summary:
                    self.on_summary(external_id, item)
                if not self.known(external_id):
                    found.append(RemoteActivity(external_id, f"{external_id}_ACTIVITY.fit"))
            if reached_synced or len(items) < PAGE_SIZE:
                break
            start += PAGE_SIZE
        # Oldest first, so an interrupted backfill fills history in order.
        found.reverse()
        next_cursor = newest.isoformat() if newest else cursor
        return Page(tuple(found), next_cursor)

    def download(self, activity: RemoteActivity) -> bytes:
        return self.download_file(activity)[1]

    def download_file(self, activity: RemoteActivity) -> tuple[str, bytes]:
        """Return (filename, bytes). Recent activities arrive as FIT; older uploads
        (for example from 2014) arrive as TCX or GPX inside the same ZIP wrapper."""
        if self.download_pause_s:
            time.sleep(self.download_pause_s)
        data = self._get(f"{DOWNLOAD_PATH}/{activity.external_id}").content
        if data[:2] != b"PK":
            return activity.filename, data  # a bare file; format checked at decode
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = [
                i
                for i in archive.infolist()
                if i.filename.lower().endswith(SUPPORTED_SUFFIXES) and "/" not in i.filename
            ]
            if len(files) != 1:
                raise ValueError(
                    f"Expected one FIT/TCX/GPX file in Garmin download, found {len(files)}"
                )
            if files[0].file_size > self.max_file_bytes:
                raise ValueError("Garmin download exceeds the configured size limit")
            return files[0].filename, archive.read(files[0])
