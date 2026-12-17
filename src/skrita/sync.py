"""Scheduled Garmin synchronization for one library.

Enabled per library with ``skrita garmin connect`` so a demo library never pulls
personal data. Runs in its own thread beside the worker. Uses wall-clock time,
so after the Mac sleeps the next check happens as soon as it wakes.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime

import httpx

from skrita.garmin_archive import GarminArchive
from skrita.garmin_changes import ChangeStore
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
RESTING_REFRESH_S = 3 * 3600
# Garmin answered 429 after about 100 requests in 35 seconds (2026-12-15), and the
# limit also blocked the token request that activity sync needs. Stay well below it.
ARCHIVE_BATCH = 30
ARCHIVE_PAUSE_S = 2.0
ARCHIVE_BACKOFF_S = 2 * 3600
# A complete read of Garmin's activity list finds activities deleted in Garmin.
CHANGES_INTERVAL_S = 7 * 24 * 3600
CHANGES_PAUSE_S = 2.0
CHANGES_BACKOFF_S = 2 * 3600
RESTING_OVERLAP_DAYS = 7  # late watch syncs revise recent days
EXPIRY_WARNING_DAYS = 14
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
        archive_pause_s: float = ARCHIVE_PAUSE_S,
        changes_pause_s: float = CHANGES_PAUSE_S,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.library = library
        self.tokens = PersonalTokenClient(key, client)
        self.client = client
        self.interval_s = interval_s
        self.download_pause_s = download_pause_s
        self.clock = clock
        self._next_attempt = 0.0
        self._requested = False
        self._next_resting = 0.0
        self._next_archive = 0.0
        self.archive_pause_s = archive_pause_s
        self.archive = GarminArchive(library)
        self.changes = ChangeStore(library)
        self.changes_pause_s = changes_pause_s
        self._sleep = sleep
        self._next_changes = 0.0
        self._wake = threading.Event()

    def request(self) -> None:
        """Ask the background loop to check Garmin now (a "Sync now" button).

        A request made while a pass is running triggers another pass right after.
        """
        self._requested = True
        self._wake.set()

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

    def _store_summary(self, external_id: str, item: dict):
        """Keep Garmin's own summary as a reference for validating Skrita's results.

        First notes edits and sport changes against the previous summary. That is
        only a report, so a problem there must never stop the sync.
        """
        try:
            self.changes.observe(external_id, item)
        except Exception as exc:
            log.warning("Garmin changes not checked (%s)", _safe_error(exc))
        with self.library.db.transaction() as c:
            c.execute(
                """INSERT INTO provider_summaries VALUES (?,?,?,?,?)
                ON CONFLICT(provider,account,external_id) DO UPDATE SET
                summary_json=excluded.summary_json,fetched_at=excluded.fetched_at""",
                (PROVIDER, ACCOUNT, external_id, json.dumps(item, sort_keys=True), now_iso()),
            )

    def set_key_expiry(self, expires_on: date | None) -> dict:
        """Garmin does not report key expiry through the API; the user records it."""
        with self.library.db.transaction() as c:
            c.execute(
                "UPDATE sync_state SET key_expires_on=? WHERE provider=? AND account=?",
                (expires_on.isoformat() if expires_on else None, PROVIDER, ACCOUNT),
            )
        return self.status()

    def _key_days_left(self, state) -> int | None:
        if not state or not state["key_expires_on"]:
            return None
        return (date.fromisoformat(state["key_expires_on"]) - date.today()).days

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
            self._store_summary,
        )
        imported = failed = 0
        try:
            page = provider.discover(None if full else state["cursor"])
            for activity in page.activities:
                try:
                    filename, data = provider.download_file(activity)
                    self.library.submit(data, filename, PROVIDER, ACCOUNT, activity.external_id)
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
        resting_days = self._sync_resting(provider)
        return {
            "resting_days": resting_days,
            "discovered": len(page.activities),
            "imported": imported,
            "failed": failed,
            "skipped_manual": provider.skipped_manual,
        }

    def _sync_resting(self, provider: GarminProvider) -> int | None:
        """Refresh daily resting heart rate. A failure never fails the activity sync."""
        if self.clock() < self._next_resting:
            return None
        try:
            today = date.today()
            start = self.library.physiology.resting_start(today, RESTING_OVERLAP_DAYS)
            rows = provider.resting_heart_rates(start, today)
            self.library.physiology.store_resting(rows, start)
            self.library.physiology.maybe_apply()
            self._next_resting = self.clock() + RESTING_REFRESH_S
            return len(rows)
        except Exception as exc:
            log.warning("Garmin resting heart rate not updated (%s)", _safe_error(exc))
            self._next_resting = self.clock() + self.interval_s
            return None

    def check_changes(self) -> dict:
        """Read Garmin's whole activity list once and report what differs from the library.

        Deleted activities are judged only after every page was read. Raises on a
        rate limit or error; callers decide how to back off.
        """
        provider = GarminProvider(self.tokens, self._known, ACCOUNT, self.client)
        listed: set[str] = set()

        def note(item: dict):
            if "activityId" in item:
                external_id = str(item["activityId"])
                listed.add(external_id)
                if not (item.get("manualActivity") or item.get("isManualActivity")):
                    self._store_summary(external_id, item)

        complete = provider.list_all(
            note, self.changes_pause_s, self._sleep, interrupted=lambda: self._requested
        )
        result = {"listed": len(listed), "complete": complete, "deleted": None}
        if not complete:
            return result
        result["deleted"] = self.changes.evaluate_deleted(listed)
        if listed:  # an empty list says nothing; try again soon
            with self.library.db.transaction() as c:
                c.execute(
                    "UPDATE sync_state SET last_change_listing=? WHERE provider=? AND account=?",
                    (datetime.fromtimestamp(self.clock(), UTC).isoformat(), PROVIDER, ACCOUNT),
                )
        return result

    def _changes_due(self) -> bool:
        if self.clock() < self._next_changes:
            return False
        state = self._state()
        last = state["last_change_listing"] if state else None
        return not last or self.clock() - datetime.fromisoformat(last).timestamp() >= (
            CHANGES_INTERVAL_S
        )

    def _maybe_check_changes(self):
        """Weekly, after new activities are imported. A failure never fails the sync."""
        try:
            if not self._changes_due():
                return
            self._next_changes = self.clock() + CHANGES_BACKOFF_S  # until it succeeds
            result = self.check_changes()
            if result["complete"] and result["listed"]:
                self._next_changes = 0.0
        except GarminRetryableError as exc:
            self._next_changes = self.clock() + max(exc.retry_after_seconds, CHANGES_BACKOFF_S)
        except Exception as exc:
            log.warning("Garmin changes not checked (%s)", _safe_error(exc))

    def sync_archive(self, limit: int = ARCHIVE_BATCH) -> dict:
        """Store one batch of everything else Garmin reports (see garmin_archive.py).

        Stops early for a "Sync now" request, so it never delays new activities.
        """
        provider = GarminProvider(self.tokens, self._known, ACCOUNT, self.client)
        return self.archive.run(
            provider, limit, self.archive_pause_s, interrupted=lambda: self._requested
        )

    def _maybe_archive(self):
        if self.clock() < self._next_archive:
            return
        self._next_archive = self.clock() + self.interval_s
        try:
            result = self.sync_archive()
            if result["rejected"]:
                log.info("Garmin declined %s data requests", result["rejected"])
        except GarminRetryableError as exc:
            self._next_archive = self.clock() + max(exc.retry_after_seconds, ARCHIVE_BACKOFF_S)
        except Exception as exc:
            log.warning("Garmin data archive not updated (%s)", _safe_error(exc))

    def maybe_run(self) -> dict | None:
        """Run if due. Never raises; schedules the next attempt with backoff."""
        if (not self._requested and self.clock() < self._next_attempt) or not self.enabled():
            return None
        self._requested = False
        days_left = self._key_days_left(self._state())
        if days_left is not None and days_left <= EXPIRY_WARNING_DAYS:
            log.warning("Garmin key expires in %s days; create and store a new key", days_left)
        try:
            result = self.run()
            self._next_attempt = self.clock() + self.interval_s
            if result["imported"]:
                log.info("Garmin sync imported %s activities", result["imported"])
            self._maybe_check_changes()
            self._maybe_archive()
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
            self._wake.wait(check_every_s)
            self._wake.clear()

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
            # Delay from the newest activity's end to Skrita storing it. Includes the
            # watch-to-phone-to-Connect sync, so it is the latency the user sees.
            latest = c.execute(
                """SELECT p.external_id, json_extract(p.summary_json,'$.endTimeGMT') AS ended,
                s.created_at AS stored FROM provider_summaries p JOIN sources s
                ON s.provider=p.provider AND s.account=p.account AND s.external_id=p.external_id
                WHERE p.provider=? AND p.account=?
                ORDER BY json_extract(p.summary_json,'$.beginTimestamp') DESC LIMIT 1""",
                (PROVIDER, ACCOUNT),
            ).fetchone()
        latest_delay = None
        if latest and latest["ended"]:
            ended = datetime.fromisoformat(latest["ended"].replace(" ", "T")).replace(tzinfo=UTC)
            stored = datetime.fromisoformat(latest["stored"])
            minutes = (stored - ended).total_seconds() / 60
            # Over two days means it was backfilled, not picked up by a routine check.
            latest_delay = round(minutes, 1) if minutes <= 2 * 24 * 60 else None
        days_left = self._key_days_left(state)
        return {
            "connected": bool(state and state["enabled"]),
            "key_expires_on": state["key_expires_on"] if state else None,
            "key_days_left": days_left,
            "key_expiry_warning": days_left is not None and days_left <= EXPIRY_WARNING_DAYS,
            "key_in_keychain": self.tokens._key() is not None,
            "newest_activity_start": state["cursor"] if state else None,
            "last_attempt": state["last_attempt"] if state else None,
            "last_success": state["last_success"] if state else None,
            "last_error": state["last_error"] if state else None,
            "imported_activities": activities,
            "download_failures": failures,
            "open_changes": self.changes.open_count(),
            "newest_activity_end_to_stored_minutes": latest_delay,
            "poll_interval_s": self.interval_s,
        }
