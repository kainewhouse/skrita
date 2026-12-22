from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_insights import TODAY, ago, library_of

from skrita.api import create_app
from skrita.backup import backup_library, restore_library
from skrita.coach import facts
from skrita.config import Settings
from skrita.insights import InsightsService, build
from skrita.library import Library
from skrita.session_log import Entry


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(tmp_path / "library"))
    with TestClient(app, headers={"X-Skrita-Client": "local"}) as c:
        yield c


def entry(**changes):
    return {"day": TODAY.isoformat(), "text": "Heavy squat", "strength": True} | changes


def listing(client):
    return client.get("/api/log", params={"today": TODAY.isoformat()}).json()


def test_entries_are_stored_listed_and_deleted(client):
    assert "session_log" in client.get("/api/capabilities").json()["features"]
    assert listing(client) == {"about": "", "entries": []}
    later = (TODAY + timedelta(days=1)).isoformat()
    first = client.post("/api/log", json=entry(minutes=50, pain=0, text="  Heavy\nsquat ")).json()
    client.post("/api/log", json=entry(day=later, text="Deadlift"))
    client.post("/api/log", json=entry(day=ago(28).isoformat(), text="Too old to list"))
    shown = listing(client)["entries"]
    assert [e["text"] for e in shown] == ["Deadlift", "Heavy squat"]
    assert shown[1] == entry(id=first["id"], minutes=50, pain=0)
    assert shown[0]["pain"] is None and shown[0]["minutes"] is None
    assert client.delete(f"/api/log/{first['id']}").status_code == 200
    assert client.delete(f"/api/log/{first['id']}").status_code == 404
    assert [e["text"] for e in listing(client)["entries"]] == ["Deadlift"]


@pytest.mark.parametrize(
    "bad", [{"text": " "}, {"text": "x" * 501}, {"pain": 11}, {"minutes": 0}, {"day": "soon"}]
)
def test_bad_entries_are_refused(client, bad):
    assert client.post("/api/log", json=entry(**bad)).status_code == 422
    assert listing(client)["entries"] == []


def test_about_is_replaced_and_limited(client):
    assert client.put("/api/log/about", json={"text": " Sore knee "}).json() == {
        "about": "Sore knee"
    }
    client.put("/api/log/about", json={"text": "Better"})
    assert client.put("/api/log/about", json={"text": "x" * 2001}).status_code == 422
    assert listing(client)["about"] == "Better"


def test_the_log_is_read_backed_up_and_never_becomes_an_activity(client, tmp_path):
    client.post("/api/log", json=entry())
    client.post("/api/log", json=entry(day=(TODAY + timedelta(days=8)).isoformat()))
    client.put("/api/log/about", json={"text": "Sore knee"})
    library = client.app.state.library
    inputs = InsightsService(library).read("UTC", TODAY)[2]
    assert [e.day for e in inputs.log] == [TODAY] and inputs.about == "Sore knee"
    assert library.list_activities() == []
    backup_library(library, tmp_path / "copy")
    restore_library(tmp_path / "copy", tmp_path / "restored")
    restored = Library(Settings(tmp_path / "restored"))
    assert InsightsService(restored).read("UTC", TODAY)[2].about == "Sore knee"


def note(day, strength=True, **changes):
    values = {"id": "x", "day": day, "text": "Heavy squat", "minutes": None, "pain": None}
    return Entry(**(values | changes), strength=strength)


@pytest.mark.parametrize(
    ("log", "asked"),
    [
        ([], True),
        ([note(ago(27))], False),
        ([note(ago(28))], True),
        ([note(ago(2), strength=False)], True),
        ([note(ago(-1))], True),  # a plan is not a session
    ],
)
def test_logged_strength_work_settles_the_strength_reminder(log, asked):
    inputs = library_of()
    inputs.log = log
    items = {item["id"] for item in build(inputs, TODAY)["focus"]}
    assert ("strength" in items) is asked


def test_the_coach_reads_the_log():
    inputs = library_of()
    inputs.about = "Patellar tendon pain. Lift twice a week."
    inputs.log = [note(TODAY, minutes=45, pain=2), note(ago(-1), text="Deadlift")]
    text = facts(build(inputs, TODAY), inputs, TODAY)
    assert "ABOUT THEM, IN THEIR OWN WORDS\nPatellar tendon pain." in text
    assert "own log (strength): Heavy squat (45 min, pain 2 out of 10)" in text
    assert f"PLANNED BY THEM\n- Mon {ago(-1)}: own log (strength): Deadlift" in text
    assert "Today already has a session above" in text
    inputs.about, inputs.log = "", []
    text = facts(build(inputs, TODAY), inputs, TODAY)
    assert "ABOUT THEM" not in text and "PLANNED" not in text
