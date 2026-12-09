from dataclasses import dataclass
from typing import Protocol

from skrita.jobs import now_iso
from skrita.library import Library


@dataclass(frozen=True)
class RemoteActivity:
    external_id: str
    filename: str


@dataclass(frozen=True)
class Page:
    activities: tuple[RemoteActivity, ...]
    next_cursor: str | None
    has_more: bool = False


class Provider(Protocol):
    name: str
    account: str

    def discover(self, cursor: str | None) -> Page: ...
    def download(self, activity: RemoteActivity) -> bytes: ...


def sync_page(library: Library, provider: Provider) -> Page:
    """Checkpoint after every page's originals and jobs are durable.

    A failed download does not advance the cursor. Retrying safely resubmits earlier
    items. Decode failures remain visible jobs and do not lose the original file.
    Providers must make cursor replay safe and supply stable external IDs.
    """
    with library.db.connect() as c:
        state = c.execute(
            "SELECT cursor FROM sync_state WHERE provider=? AND account=?",
            (provider.name, provider.account),
        ).fetchone()
    cursor = state["cursor"] if state else None
    try:
        page = provider.discover(cursor)
        if page.has_more and page.next_cursor == cursor:
            raise ValueError("Provider pagination cursor did not advance")
        for activity in page.activities:
            library.submit(
                provider.download(activity),
                activity.filename,
                provider.name,
                provider.account,
                activity.external_id,
            )
        with library.db.transaction() as c:
            c.execute(
                """INSERT INTO sync_state(provider,account,cursor,last_success,last_error)
                VALUES (?,?,?,?,NULL) ON CONFLICT(provider,account)
                DO UPDATE SET cursor=excluded.cursor,last_success=excluded.last_success,last_error=NULL""",
                (provider.name, provider.account, page.next_cursor, now_iso()),
            )
        return page
    except Exception as exc:
        # Persist only the exception type; URLs, headers, or service bodies can contain secrets.
        with library.db.transaction() as c:
            c.execute(
                """INSERT INTO sync_state(provider,account,last_error) VALUES (?,?,?)
                ON CONFLICT(provider,account) DO UPDATE SET last_error=excluded.last_error""",
                (provider.name, provider.account, f"Sync failed ({type(exc).__name__})"),
            )
        raise
