"""Scheduled Garmin synchronization for one library.

Enabled per library with ``skrita garmin connect`` so a demo library never pulls
personal data. Runs in its own thread beside the worker. Uses wall-clock time,
so after the Mac sleeps the next check happens as soon as it wakes.
"""

import logging
import threading
import time
from collections.abc import Callable

import httpx

from skrita.jobs import now_iso
from skrita.library import Library
from skrita.providers.garmin import (
    GarminAuthError,
    GarminNotConfigured,
    GarminProvider,
    GarminRetryableError,
    PersonalTokenClient,
)
from skrita.secrets import garmin_key

log = logging.getLogger(__name__)
PROVIDER, ACCOUNT = "garmin", "personal"
MAX_ATTEMPTS = 3  # per activity download, before it is skipped until a --retry-failed run
AUTH_BACKOFF_S = 6 * 3600
_OWN_ERRORS = (GarminAuthError, GarminNotConfigured, GarminRetryableError, ValueError)


def _safe_error(exc: Exception) -> str:
    # Our own messages are written to be safe. Anything else may carry URLs or
    # response bodies, so keep only its type.
    return str(exc)[:300] if isinstance(exc, _OWN_ERRORS) else type(exc).__name__


class GarminSync:
    def __init__(
        self,
        library: Library,
        key: Callable[[], str | None] = garmin_key,
        client: httpx.Client | None = None,
        interval_s: float = 900,
        download_pause_s: float = 0.25,
        clock: Callable[[], float] = time.time,
    ):
        self.library = library
        self.tokens = PersonalTokenClient(key, client)
        self.client = client
        self.interval_s = interval_s
        self.download_pause_s = download_pause_s
        self.clock = clock
        self._next_attempt = 0.0

    def _state(self):
        with self.library.db.connect() as c:
            return c.execute(
                "SELECT * FROM sync_state WHERE provider=? AND account=?", (PROVIDER, ACCOUNT)
            ).fetchone()

    def enabled(self) -> bool:
        state = self._state()
        return bool(state and state["enabled"])

    def connect(self) -> dict:
        """Verify the key works, then enable polling for this library."""
        self.tokens.invalidate()
        self.tokens.token()
        with self.library.db.transaction() as c:
            c.execute(
                """INSERT INTO sync_state(provider,account,enabled,last_error) VALUES (?,?,1,NULL)
                ON CONFLICT(provider,account) DO UPDATE SET enabled=1,last_error=NULL""",
                (PROVIDER, ACCOUNT),
            )
        return self.status()

    def disconnect(self) -> dict:
        with self.library.db.transaction() as c:
            c.execute(
                "UPDATE sync_state SET enabled=0 WHERE provider=? AND account=?",
                (PROVIDER, ACCOUNT),
            )
        return self.status()

    def _known(self, external_id: str) -> bool:
        with self.library.db.connect() as c:
            return bool(
                c.execute(
                    """SELECT 1 FROM sources WHERE provider=? AND account=? AND external_id=?
                    UNION ALL SELECT 1 FROM provider_failures WHERE provider=? AND account=?
                    AND external_id=? AND attempts>=?""",
                    (PROVIDER, ACCOUNT, external_id) * 2 + (MAX_ATTEMPTS,),
                ).fetchone()
            )

    def run(self, full: bool = False, retry_failed: bool = False) -> dict:
        """One sync pass. The first pass for a library backfills all history."""
        state = self._state()
        if not state or not state["enabled"]:
            raise GarminNotConfigured("Garmin sync is not connected for this library")
        with self.library.db.transaction() as c:
            c.execute(
                "UPDATE sync_state SET last_attempt=? WHERE provider=? AND account=?",
                (now_iso(), PROVIDER, ACCOUNT),
            )
            if retry_failed:
                c.execute(
                    "DELETE FROM provider_failures WHERE provider=? AND account=?",
                    (PROVIDER, ACCOUNT),
                )
        provider = GarminProvider(
            self.tokens,
            self._known,
            ACCOUNT,
            self.client,
            self.library.settings.max_file_bytes,
            self.download_pause_s,
        )
        imported = failed = 0
        try:
            page = provider.discover(None if full else state["cursor"])
            for activity in page.activities:
                try:
                    data = provider.download(activity)
                    self.library.submit(
                        data, activity.filename, PROVIDER, ACCOUNT, activity.external_id
                    )
                except (GarminAuthError, GarminNotConfigured, GarminRetryableError):
                    raise  # whole-run problems: stop without advancing the cursor
                except Exception as exc:  # one bad activity must not block the rest
                    failed += 1
                    with self.library.db.transaction() as c:
                        c.execute(
                            """INSERT INTO provider_failures VALUES (?,?,?,1,?,?)
                            ON CONFLICT(provider,account,external_id) DO UPDATE SET
                            attempts=attempts+1,error=excluded.error,last_attempt=excluded.last_attempt""",
                            (
                                PROVIDER,
                                ACCOUNT,
                                activity.external_id,
                                _safe_error(exc),
                                now_iso(),
                            ),
                        )
                    continue
                imported += 1
                with self.library.db.transaction() as c:
                    c.execute(
                        "DELETE FROM provider_failures WHERE provider=? AND account=? AND external_id=?",
                        (PROVIDER, ACCOUNT, activity.external_id),
                    )
            with self.library.db.transaction() as c:
                c.execute(
                    """UPDATE sync_state SET cursor=?,last_success=?,last_error=?
                    WHERE provider=? AND account=?""",
                    (
                        page.next_cursor,
                        now_iso(),
                        f"{failed} activities could not be downloaded" if failed else None,
                        PROVIDER,
                        ACCOUNT,
                    ),
                )
        except Exception as exc:
            with self.library.db.transaction() as c:
                c.execute(
                    "UPDATE sync_state SET last_error=? WHERE provider=? AND account=?",
                    (f"Sync failed: {_safe_error(exc)}", PROVIDER, ACCOUNT),
                )
            raise
        return {
            "discovered": len(page.activities),
            "imported": imported,
            "failed": failed,
            "skipped_manual": provider.skipped_manual,
        }

    def maybe_run(self) -> dict | None:
        """Run if due. Never raises; schedules the next attempt with backoff."""
        if self.clock() < self._next_attempt or not self.enabled():
            return None
        try:
            result = self.run()
            self._next_attempt = self.clock() + self.interval_s
            if result["imported"]:
                log.info("Garmin sync imported %s activities", result["imported"])
            return result
        except GarminRetryableError as exc:
            self._next_attempt = self.clock() + max(exc.retry_after_seconds, 60)
        except (GarminAuthError, GarminNotConfigured) as exc:
            log.warning("Garmin sync needs attention: %s", exc)
            self._next_attempt = self.clock() + AUTH_BACKOFF_S
        except Exception as exc:
            log.warning("Garmin sync failed (%s); will retry", _safe_error(exc))
            self._next_attempt = self.clock() + self.interval_s
        return None

    def run_forever(self, stop: threading.Event, check_every_s: float = 30):
        while not stop.is_set():
            self.maybe_run()
            stop.wait(check_every_s)

    def status(self) -> dict:
        state = self._state()
        with self.library.db.connect() as c:
            activities = c.execute(
                "SELECT count(*) FROM sources WHERE provider=? AND account=?", (PROVIDER, ACCOUNT)
            ).fetchone()[0]
            failures = c.execute(
                "SELECT count(*) FROM provider_failures WHERE provider=? AND account=?",
                (PROVIDER, ACCOUNT),
            ).fetchone()[0]
        return {
            "connected": bool(state and state["enabled"]),
            "key_in_keychain": self.tokens._key() is not None,
            "newest_activity_start": state["cursor"] if state else None,
            "last_attempt": state["last_attempt"] if state else None,
            "last_success": state["last_success"] if state else None,
            "last_error": state["last_error"] if state else None,
            "imported_activities": activities,
            "download_failures": failures,
            "poll_interval_s": self.interval_s,
        }
