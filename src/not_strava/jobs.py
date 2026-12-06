import json
import time
from datetime import UTC, datetime
from uuid import uuid4

from not_strava.db import Database


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def enqueue(connection, kind: str, key: str, payload: dict, rerun: bool = False) -> str:
    existing = connection.execute(
        "SELECT id,status FROM jobs WHERE dedupe_key=?", (key,)
    ).fetchone()
    now = now_iso()
    if existing:
        if rerun and existing["status"] == "running":
            connection.execute(
                "UPDATE jobs SET rerun_requested=1,updated_at=? WHERE id=?", (now, existing["id"])
            )
        if rerun and existing["status"] in {"succeeded", "failed"}:
            connection.execute(
                "UPDATE jobs SET status='queued',attempts=0,error=NULL,available_at=?,updated_at=? WHERE id=?",
                (time.time(), now, existing["id"]),
            )
        return existing["id"]
    id_ = str(uuid4())
    connection.execute(
        """INSERT INTO jobs(id,kind,dedupe_key,payload,status,available_at,created_at,updated_at)
        VALUES (?,?,?,?, 'queued',?,?,?)""",
        (id_, kind, key, json.dumps(payload), time.time(), now, now),
    )
    return id_


class Queue:
    def __init__(self, db: Database, worker_id: str | None = None, lease_seconds: int = 300):
        self.db, self.worker_id, self.lease_seconds = db, worker_id or str(uuid4()), lease_seconds

    def claim(self) -> dict | None:
        now = time.time()
        with self.db.transaction() as connection:
            # A crash at the final attempt must become visible, not remain running forever.
            connection.execute(
                """UPDATE jobs SET status='failed',error='Worker lease expired after final attempt',
                updated_at=? WHERE status='running' AND lease_until<? AND attempts>=max_attempts""",
                (now_iso(), now),
            )
            row = connection.execute(
                """SELECT * FROM jobs WHERE attempts<max_attempts AND
                ((status='queued' AND available_at<=?) OR (status='running' AND lease_until<?))
                ORDER BY created_at,id LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """UPDATE jobs SET status='running',attempts=attempts+1,lease_until=?,
                worker_id=?,updated_at=? WHERE id=?""",
                (now + self.lease_seconds, self.worker_id, now_iso(), row["id"]),
            )
            result = dict(row)
            result["attempts"] += 1
            result["payload"] = json.loads(result["payload"])
            return result

    def heartbeat(self, id_: str) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute(
                "UPDATE jobs SET lease_until=? WHERE id=? AND worker_id=? AND status='running'",
                (time.time() + self.lease_seconds, id_, self.worker_id),
            )
            return cursor.rowcount == 1

    def finish(self, id_: str):
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE jobs SET status=CASE WHEN rerun_requested=1 THEN 'queued' ELSE 'succeeded' END,
                attempts=CASE WHEN rerun_requested=1 THEN 0 ELSE attempts END,
                available_at=CASE WHEN rerun_requested=1 THEN 0 ELSE available_at END,
                rerun_requested=0,lease_until=NULL,error=NULL,updated_at=?
                WHERE id=? AND worker_id=? AND status='running'""",
                (now_iso(), id_, self.worker_id),
            )

    def fail(self, job: dict, error: str, permanent: bool = False):
        terminal = permanent or job["attempts"] >= job["max_attempts"]
        delay = min(3600, 5 * 2 ** (job["attempts"] - 1))
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE jobs SET status=?,error=?,lease_until=NULL,available_at=?,updated_at=?
                WHERE id=? AND worker_id=? AND status='running'""",
                (
                    "failed" if terminal else "queued",
                    error,
                    time.time() + delay,
                    now_iso(),
                    job["id"],
                    self.worker_id,
                ),
            )

    def retry(self, id_: str) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute(
                """UPDATE jobs SET status='queued',attempts=0,error=NULL,available_at=?,updated_at=?
                WHERE id=? AND status='failed'""",
                (time.time(), now_iso(), id_),
            )
            return cursor.rowcount == 1
