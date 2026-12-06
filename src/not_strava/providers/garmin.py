"""Documented token exchange only. Do not guess activity URLs from unofficial clients.

Source checked 2026-12-06:
https://developer.garmin.com/gc-developer-program/personal/personal-api/
Actual account access and endpoint response contracts remain an explicit gate.
"""

import time
from collections.abc import Callable

import httpx

TOKEN_URL = "https://personal.connectapi.garmin.com/personalapitoken-service/personal-api/personal-api-key/token"


class GarminNotConfigured(RuntimeError):
    pass


class GarminAuthError(RuntimeError):
    pass


class GarminRetryableError(RuntimeError):
    def __init__(self, retry_after_seconds: int):
        super().__init__("Garmin temporarily unavailable; retry later")
        self.retry_after_seconds = retry_after_seconds


class PersonalTokenClient:
    """Secret callback keeps key storage outside the network client.

    This is a tested protocol scaffold; token JSON field names must be confirmed
    against the live account before enabling production synchronization.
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
            raise GarminAuthError("Garmin key rejected or expired; reconnect required")
        if response.status_code == 429 or response.status_code >= 500:
            value = response.headers.get("Retry-After", "60")
            delay = max(1, min(86400, int(value))) if value.isdigit() else 60
            raise GarminRetryableError(delay)
        if not response.is_success:
            raise GarminAuthError(f"Garmin token request failed (HTTP {response.status_code})")
        try:
            body = response.json()
            token, expires = body["access_token"], float(body["expires_in"])
            if not isinstance(token, str) or not token or not 60 < expires <= 86400:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise GarminAuthError(
                "Unverified Garmin token response contract; update the adapter from official docs"
            ) from None
        self._token = token
        self._expires_at = time.monotonic() + expires - 60
        return token

    def invalidate(self):
        self._token, self._expires_at = None, 0.0


class GarminProvider:
    name = "garmin"

    def __init__(self, account: str = "personal"):
        self.account = account

    def discover(self, cursor):
        raise GarminNotConfigured(
            "Garmin discovery/download contract awaits official endpoint and account verification"
        )

    def download(self, activity):
        raise GarminNotConfigured("Garmin activity download is not configured")
