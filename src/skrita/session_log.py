"""Sessions and background the owner writes down (docs/ALGORITHMS.md, "Session log").

Entries never become activities: they have no load and change no total. Insights uses
them to know about strength work, and the coach reads them.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, field_validator

from skrita.jobs import now_iso

if TYPE_CHECKING:
    from skrita.db import Database

TEXT_LIMIT = 500
ABOUT_LIMIT = 2000


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    day: date
    text: str
    strength: bool
    minutes: int | None
    pain: int | None  # 0 none to 10 worst


class EntryInput(BaseModel):
    day: date
    text: str = Field(max_length=TEXT_LIMIT)
    strength: bool = False
    minutes: int | None = Field(None, ge=1, le=1440)
    pain: int | None = Field(None, ge=0, le=10)

    @field_validator("text")
    @classmethod
    def written(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Write what you did")
        return value


class AboutInput(BaseModel):
    text: str = Field(max_length=ABOUT_LIMIT)


class SessionLog:
    def __init__(self, db: "Database"):
        self.db = db

    def entries(self, start: date, end: date) -> list[Entry]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT * FROM session_log WHERE day BETWEEN ? AND ? ORDER BY day,created_at,id",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        return [
            Entry(
                r["id"],
                date.fromisoformat(r["day"]),
                r["text"],
                bool(r["strength"]),
                r["minutes"],
                r["pain"],
            )
            for r in rows
        ]

    def about(self) -> str:
        with self.db.connect() as c:
            row = c.execute("SELECT text FROM about_owner WHERE singleton=1").fetchone()
        return row["text"] if row else ""

    def state(self, today: date, days: int = 28) -> dict:
        """Recent and planned entries, newest first, with the background text."""
        found = self.entries(today - timedelta(days=days - 1), today + timedelta(days=365))
        return {
            "about": self.about(),
            "entries": [
                {
                    "id": e.id,
                    "day": e.day.isoformat(),
                    "text": e.text,
                    "strength": e.strength,
                    "minutes": e.minutes,
                    "pain": e.pain,
                }
                for e in reversed(found)
            ],
        }

    def add(self, entry: EntryInput) -> str:
        id_ = str(uuid.uuid4())
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO session_log VALUES (?,?,?,?,?,?,?)",
                (
                    id_,
                    entry.day.isoformat(),
                    entry.text,
                    int(entry.strength),
                    entry.minutes,
                    entry.pain,
                    now_iso(),
                ),
            )
        return id_

    def delete(self, id_: str) -> bool:
        with self.db.connect() as c:
            return c.execute("DELETE FROM session_log WHERE id=?", (id_,)).rowcount > 0

    def set_about(self, text: str) -> None:
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO about_owner VALUES (1,?,?) ON CONFLICT(singleton) "
                "DO UPDATE SET text=excluded.text,updated_at=excluded.updated_at",
                (text.strip(), now_iso()),
            )
