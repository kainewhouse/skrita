import json
import sys
import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_insights import TODAY, ago, library_of, row

from skrita import coach, service
from skrita.api import create_app
from skrita.coach import CoachError, CoachService, Provider, facts, numbers, problems, write
from skrita.config import Settings
from skrita.insights import Inputs, Night, build


def morning(**changes):
    rows, nights = [], {}
    made = library_of()
    inputs = made if isinstance(made, Inputs) else Inputs(*made)
    rows, nights = inputs.rows, inputs.nights
    rows.append(row(ago(3), sport="running", distance=10000.0))
    inputs = Inputs(nights, {}, rows)
    insights = build(inputs, TODAY)
    insights["today"] |= changes
    return insights, inputs


def day_plan(back, **changes):
    return {
        "date": (TODAY + timedelta(days=back)).isoformat(),
        "effort": "easy",
        "minutes": 40,
        "run_distance": None,
        "session": "Ride easily, with 6 x 20 seconds quicker at the end.",
        "why": "Easy work builds volume.",
    } | changes


def note(*days, **changes):
    return {
        "headline": "Keep it easy today.",
        "summary": "You are recovering well.",
        "days": list(days) or [day_plan(0), day_plan(1), day_plan(2)],
        "watch": "Rest if you feel ill.",
    } | changes


def check(answer, units="metric", **today):
    insights, inputs = morning(**today)
    return problems(answer, facts(insights, inputs, TODAY, units), insights, TODAY, units)


def test_facts_hold_rounded_results_and_no_names_or_identifiers():
    insights, inputs = morning()
    text = facts(insights, inputs, TODAY)
    assert f"Date: Sunday {TODAY}" in text
    assert insights["today"]["title"] in text
    assert "running 60 min, 10.0 km" in text
    assert "Fictional" not in text  # activity names stay here
    assert inputs.rows[-1].id not in text
    assert "http" not in text
    assert max(len(str(n).split(".")[1]) for n in numbers(text)) == 1
    assert "running 60 min, 6.2 mi" in facts(insights, inputs, TODAY, "imperial")


def test_facts_say_when_there_is_no_reading():
    inputs = Inputs({ago(0): Night(sleep_s=None)}, {}, [])
    text = facts(build(inputs, TODAY), inputs, TODAY)
    assert "sleep unknown h, HRV unknown ms" in text
    assert "no overnight reading" in text and "Training: nothing yet" in text


def test_a_sound_answer_passes():
    assert check(note()) == []


@pytest.mark.parametrize(
    ("answer", "today", "expected"),
    [
        ({}, {}, "exactly the requested fields"),
        (note(day_plan(0), day_plan(1)), {}, "days must cover"),
        (note(day_plan(1), day_plan(2), day_plan(3)), {}, "days must cover"),
        (note(day_plan(0, effort="max"), day_plan(1), day_plan(2)), {}, "valid date"),
        (note(day_plan(0, minutes=True), day_plan(1), day_plan(2)), {}, "valid date"),
        (note(day_plan(0, session=" "), day_plan(1), day_plan(2)), {}, "must be text"),
        (note(headline="x" * 91), {}, "too long"),
        (note(day_plan(0, effort="moderate"), day_plan(1), day_plan(2)), {"state": "easy"}, "rest"),
        (
            note(day_plan(0, effort="hard"), day_plan(1), day_plan(2, effort="hard")),
            {"state": "ready"},
            "one hard day",
        ),
        (note(day_plan(0, effort="rest"), day_plan(1), day_plan(2)), {}, "rest day"),
        (note(day_plan(0), day_plan(1), day_plan(2, run_distance=11.2)), {}, "longer than the cap"),
        (note(summary="Your HRV fell 37.5%."), {}, "not in the summary: 37.5"),
    ],
)
def test_unsound_answers_are_rejected(answer, today, expected):
    assert expected in " ".join(check(answer, **({"state": "steady"} | today)))


def test_run_cap_is_checked_in_the_shown_unit():
    long = note(day_plan(0), day_plan(1), day_plan(2, run_distance=6.9))
    assert check(long, "metric") == []  # km
    assert "longer than the cap" in " ".join(check(long, "imperial"))  # 11.1 km


def test_sessions_may_describe_intervals_but_explanations_may_not_invent_numbers():
    fine = day_plan(0, session="Ride 45 minutes with 12 x 30 seconds quicker.")
    assert check(note(fine, day_plan(1), day_plan(2))) == []
    invented = day_plan(0, why="It adds 12.7 to your score.")
    assert "12.7" in " ".join(check(note(invented, day_plan(1), day_plan(2))))


def provider(id_, *answers, place=sys.executable):
    left = list(answers)
    asked = []

    def ask(command, prompt):
        asked.append(prompt)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return Provider(id_, id_.title(), (place,), ask), asked


def attempt(*providers):
    insights, inputs = morning(state="steady")
    text = facts(insights, inputs, TODAY)
    return write(text, insights, TODAY, "metric", tuple(providers))


def test_models_are_tried_in_order():
    missing, _ = provider("missing", place="/nowhere/model")
    limited, _ = provider("limited", CoachError("took too long"))
    wrong, asked = provider("wrong", note(headline="x" * 91), note(headline="x" * 91))
    good, _ = provider("good", note())
    unused, spare = provider("unused", note())
    answer, used, failed = attempt(missing, limited, wrong, good, unused)
    assert answer == note() and used is good and spare == []
    assert [f["provider"] for f in failed] == ["Missing", "Limited", "Wrong"]
    assert failed[0]["reason"] == "is not installed"
    assert len(asked) == 2 and "too long" in asked[1] and "too long" not in asked[0]


def test_a_second_try_can_fix_an_answer():
    first, asked = provider("first", note(headline="x" * 91), note())
    assert attempt(first)[1:] == (first, []) and len(asked) == 2


def test_no_model_left_names_every_reason():
    one, _ = provider("one", CoachError("took too long"))
    two, _ = provider("two", place="/nowhere/model")
    with pytest.raises(CoachError, match="One took too long; Two is not installed"):
        attempt(one, two)


@pytest.fixture
def program(tmp_path):
    """A stand-in command that records its input and prints a prepared reply."""

    def build_(reply, code=0):
        path = tmp_path / "model"
        path.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            f"with open({str(tmp_path / 'calls')!r}, 'a') as f:\n"
            "    f.write(json.dumps([sys.argv[1:], sys.stdin.read(), dict(os.environ)]) + '\\n')\n"
            f"print({reply!r})\nsys.exit({code})\n"
        )
        path.chmod(0o700)
        return str(path)

    def calls():
        return [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]

    return build_, calls


def lines(*events):
    return "\n".join(["not json", *(json.dumps(e) for e in events)])


REPLIES = {
    "claude": json.dumps({"is_error": False, "structured_output": {"a": 1}}),
    "codex": lines(
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Thinking"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"a": 1}'}},
    ),
    "opencode": lines(
        {"type": "text", "sessionID": "ses_1", "part": {"text": '```json\n{"a": 1}\n```'}}
    ),
}


@pytest.mark.parametrize("used", coach.PROVIDERS, ids=lambda p: p.id)
def test_programs_get_the_prompt_privately_and_no_tools(used, program, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "never-passed-on")
    make, calls = program
    assert used.ask(make(REPLIES[used.id]), "HRV 49 ms") == {"a": 1}
    arguments, prompt, environment = calls()[0]
    assert "HRV 49 ms" in prompt and "HRV 49 ms" not in " ".join(arguments)
    assert "ANTHROPIC_API_KEY" not in environment
    if used.id == "claude":
        assert arguments[arguments.index("--tools") + 1] == ""
        assert "claude-opus-5-6" in arguments and "--no-session-persistence" in arguments
    if used.id == "codex":
        assert "gpt-6.3-astra" in arguments and "--ephemeral" in arguments
        assert "shell_tool" in arguments and "read-only" in arguments
    if used.id == "opencode":
        agent = json.loads(environment["OPENCODE_CONFIG_CONTENT"])["agent"]["skrita-coach"]
        assert agent["permission"] == {"*": "deny"} and agent["tools"] == {"*": False}
        assert "openrouter/anthropic/claude-fable-5.2" in arguments
        assert calls()[1][0] == ["session", "delete", "ses_1"]


@pytest.mark.parametrize("used", coach.PROVIDERS, ids=lambda p: p.id)
@pytest.mark.parametrize("reply", ["", "Usage limit reached", '{"is_error": true}'])
def test_program_errors_become_coach_errors(used, reply, program):
    with pytest.raises(CoachError):
        used.ask(program[0](reply, code=1), "HRV 49 ms")


def test_a_slow_program_is_stopped(program, monkeypatch, tmp_path):
    slow = tmp_path / "slow"
    slow.write_text("#!/bin/sh\nexec sleep 30\n")
    slow.chmod(0o700)
    monkeypatch.setattr(coach, "TIMEOUT_S", 0.2)
    with pytest.raises(CoachError, match="took too long"):
        coach.ask_claude(str(slow), "HRV 49 ms")


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(tmp_path))
    release = threading.Event()

    def ask(command, prompt):
        assert release.wait(10)
        start = date.fromisoformat(prompt.split("\n")[0].split()[-1])
        days = [day_plan(0, date=(start + timedelta(days=n)).isoformat()) for n in range(3)]
        return note(*days)

    written = CoachService(app.state.library, (Provider("x", "Model X", (sys.executable,), ask),))
    app = create_app(Settings(tmp_path), coach=written)
    with TestClient(app, headers={"X-Skrita-Client": "local"}) as c:
        c.release, c.coach = release, written
        yield c


def finish(service_):
    for thread in threading.enumerate():
        if getattr(thread, "_target", None) == service_._work:
            thread.join(10)


def test_api_writes_one_note_in_the_background(client):
    assert "coach" in client.get("/api/capabilities").json()["features"]
    assert client.get("/api/coach").json() == {
        "running": False,
        "error": None,
        "note": None,
        "providers": ["Model X"],
    }
    query = {"tz": "America/Denver", "as_of": "2026-06-14", "units": "metric"}
    first = client.post("/api/coach", params=query)
    assert first.status_code == 202 and first.json()["running"] is True
    assert client.coach.start() is False  # one at a time
    client.release.set()
    finish(client.coach)
    body = client.get("/api/coach").json()
    assert body["running"] is False and body["error"] is None
    assert body["note"]["as_of"] == "2026-06-14" and body["note"]["model"] == "Model X"
    assert body["note"]["units"] == "metric" and len(body["note"]["days"]) == 3
    assert client.coach.path.stat().st_mode & 0o077 == 0


def test_api_rejects_bad_requests_and_recovers(client):
    assert client.post("/api/coach", params={"tz": "Mars/Base"}).status_code == 422
    assert client.post("/api/coach", params={"units": "furlongs"}).status_code == 422
    assert client.post("/api/coach", headers={"X-Skrita-Client": ""}).status_code == 403
    assert client.get("/api/coach").json()["running"] is False


def test_a_failure_keeps_the_last_note(client):
    client.release.set()
    client.post("/api/coach", params={"as_of": "2026-06-14"})
    finish(client.coach)
    client.coach.providers = (Provider("x", "Model X", ("/nowhere/model",), None),)
    client.post("/api/coach", params={"as_of": "2026-06-15"})
    finish(client.coach)
    body = client.get("/api/coach").json()
    assert body["error"] == "No model could write a note: Model X is not installed."
    assert body["note"]["as_of"] == "2026-06-14"


def test_the_coach_is_off_by_default(tmp_path):
    with TestClient(create_app(Settings(tmp_path))) as c:
        assert "coach" not in c.get("/api/capabilities").json()["features"]
        assert c.get("/api/coach").status_code == 404


def test_the_morning_note_waits_for_last_night(client, monkeypatch):
    written = client.coach
    nights = {}
    monkeypatch.setattr(
        coach.InsightsService, "read", lambda self, tz, day: (tz, day, Inputs(nights, {}, []))
    )
    written._store(timezone="America/Denver")

    def at(hour, minute=0):  # Denver is UTC-6 in June
        return written.due(
            datetime(2026, 6, 14, minute=minute, tzinfo=UTC) + timedelta(hours=hour + 6)
        )

    assert not at(4, 59) and not at(7)
    nights[date(2026, 6, 14)] = Night(sleep_s=25000.0, hrv=50.0)
    assert not at(4, 59) and at(5) and at(7)
    nights.clear()
    assert not at(9, 59) and at(10)  # no watch overnight
    assert not at(18)  # too late to be useful
    written._store(morning="2026-06-14")
    assert not at(10)  # tried once
    written._store(morning=None, note={"as_of": "2026-06-14"})
    assert not at(10)  # already written by hand


def test_the_morning_loop_tries_once(client, monkeypatch):
    written = client.coach
    started, stop = [], threading.Event()
    monkeypatch.setattr(written, "due", lambda: not written._stored().get("morning"))
    monkeypatch.setattr(written, "start", lambda zone: started.append(zone))
    monkeypatch.setattr(coach, "CHECK_SECONDS", 0.01)
    thread = threading.Thread(target=written.run_forever, args=(stop,))
    thread.start()
    stop.wait(0.2)
    stop.set()
    thread.join(5)
    assert len(started) == 1


def test_the_login_service_runs_the_coach_only_when_asked(tmp_path):
    assert "--coach" not in service.definition(tmp_path, 8766)["ProgramArguments"]
    assert "--coach" in service.definition(tmp_path, 8766, coach=True)["ProgramArguments"]
