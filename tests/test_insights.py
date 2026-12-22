import gzip
import json
import math
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.garmin_archive import window_start
from skrita.home import Row
from skrita.insights import (
    Inputs,
    Night,
    Series,
    build,
    compare,
    least_squares,
    load_response,
    read_garmin,
)

TODAY = date(2026, 6, 14)  # a Sunday


def ago(days):
    return TODAY - timedelta(days=days)


def row(day, load=100.0, sport="cycling", distance=20000.0, zones=(1200, 1200, 600, 300, 0)):
    return Row(
        id=f"{day}-{sport}",
        name="Fictional",
        sport=sport,
        start=datetime(day.year, day.month, day.day, 12, tzinfo=UTC),
        day=day,
        training_day=day,
        distance_m=distance,
        elevation_gain_m=100.0,
        moving_time_s=3600.0,
        elapsed_s=3600.0,
        analyzed=True,
        training="scored" if load is not None else "unscored",
        load=load,
        zone_seconds=tuple(float(z) for z in zones),
        below_zone_seconds=300.0,
    )


def library_of(days=200, every=3, load=100.0, dip=10.0):
    """Every third day is active; HRV falls by ``dip`` ms the night after."""
    active = {ago(n) for n in range(days) if n % every == 1}
    nights = {
        ago(n): Night(
            sleep_s=7.5 * 3600 + 600 * (n % 4),
            bed_min=270 + 10 * (n % 3),
            hrv=60 + ((n * 7 + 2) % 5) - (dip if ago(n + 1) in active else 0),
            rhr=50 + (n * 5 % 3) + (2 if ago(n + 1) in active else 0),
        )
        for n in range(days)
    }
    return Inputs(nights=nights, rows=[row(d, load) for d in sorted(active)])


def test_least_squares_recovers_a_plane():
    x = [(a, b) for a in range(4) for b in range(3)]
    fit = least_squares(x, [2 + 3 * a - b for a, b in x])
    assert fit == pytest.approx([2, 3, -1])
    assert least_squares([(1.0, 1.0)] * 5, [1.0] * 5) is None


def test_baseline_needs_two_weeks_and_never_includes_the_day_itself():
    nights = {ago(n): Night(hrv=50 + n % 2) for n in range(1, 14)}
    assert Series(nights, "hrv", True).baseline(TODAY) is None
    nights[ago(14)] = Night(hrv=50)
    before = Series(nights, "hrv", True).baseline(TODAY)
    nights[TODAY] = Night(hrv=200)
    assert Series(nights, "hrv", True).baseline(TODAY) == before


def test_expected_reading_reflects_personal_response_to_load():
    inputs = library_of()
    series = Series(inputs.nights, "hrv", True)
    loads = {r.day: r.load for r in inputs.rows}
    hard = load_response(series, loads, TODAY)  # yesterday was active
    rest = load_response(series, loads, ago(1))
    assert hard["expected"] < -0.08 < rest["expected"]
    assert (
        load_response(Series(dict(list(inputs.nights.items())[:50]), "hrv", True), loads, TODAY)
        is None
    )


def test_dip_after_training_is_not_flagged_but_an_unexplained_one_is():
    result = build(library_of(), TODAY)["today"]
    assert result["hrv"]["last"] < 0.9 * result["hrv"]["typical"]
    assert abs(result["hrv"]["unexpected_sd"]) < 1
    assert any("normal dip" in r for r in result["reasons"])

    inputs = library_of()
    inputs.nights[TODAY].hrv = 30
    inputs.nights[TODAY].rhr = 62
    result = build(inputs, TODAY)
    assert result["today"]["state"] == "recover"
    assert result["focus"][0]["id"] == "recover"
    assert result["week"]["mode"] == "recover"


def test_no_nights_gives_no_recovery_verdict():
    inputs = library_of()
    inputs.nights = {}
    result = build(inputs, TODAY)
    assert result["today"]["state"] == "unknown"
    assert result["today"]["hrv"]["position"] is None
    assert result["focus"][0]["id"] == "wear_watch"
    assert all(p["state"] == "not_enough_nights" for p in result["patterns"]["items"])


def test_empty_library_and_future_rows():
    result = build(Inputs(), TODAY)
    assert result["today"]["state"] == "unknown"
    assert result["week"]["mode"] is None and result["week"]["run_cap_m"] is None
    assert result["intensity"]["easy"] is None
    assert result["patterns"]["big_day_load"] is None
    future = build(Inputs(rows=[row(TODAY + timedelta(days=1))]), TODAY)
    assert future["week"]["so_far"] == 0


def test_pattern_needs_size_strength_and_agreement_over_time():
    controls = [(ago(n), float(n % 3)) for n in range(100)]
    steady = [(ago(n), -10.0 + n % 3) for n in range(60)]
    assert compare("a", "t", "%", steady, controls)["state"] == "clear"
    assert compare("a", "t", "%", steady[:19], controls)["state"] == "not_enough_nights"
    # Strong overall, but the effect reverses between the halves.
    flipped = [(ago(n), -30.0 + n % 3 if n < 50 else 8.0 + n % 3) for n in range(100)]
    result = compare("a", "t", "%", flipped, controls)
    assert result["difference"] < 0 and result["state"] == "no_clear_pattern"
    nothing = [(ago(n), float((n + 1) % 3)) for n in range(60)]
    assert compare("a", "t", "%", nothing, controls)["clear"] is False


def test_run_cap_uses_only_runs_in_the_last_thirty_days():
    inputs = library_of()
    inputs.rows += [
        row(ago(31), sport="running", distance=30000),
        row(ago(30), sport="running", distance=15000),
        row(ago(2), sport="cycling", distance=90000),
    ]
    plan = build(inputs, TODAY)["week"]
    assert plan["longest_run_m"] == 15000
    assert plan["run_cap_m"] == pytest.approx(16500)


def test_week_range_rebuilds_after_a_drop_and_holds_after_a_jump():
    old = [row(ago(n), 100) for n in range(29, 200, 2)]
    dropped = build(Inputs(rows=old + [row(ago(n), 30) for n in range(7, 29, 2)]), TODAY)
    jumped = build(Inputs(rows=old + [row(ago(n), 300) for n in range(7, 29, 2)]), TODAY)
    assert dropped["week"]["mode"] == "rebuild"
    assert dropped["week"]["low"] == pytest.approx(dropped["week"]["recent_week"])
    assert jumped["week"]["mode"] == "hold"
    assert "rebuild" in [f["id"] for f in dropped["focus"]]
    assert "hold" in [f["id"] for f in jumped["focus"]]


def test_block_compares_only_with_complete_history():
    short = {m["id"]: m for m in build(library_of(days=100), TODAY)["block"]["measures"]}
    assert short["load"]["usual"] is None and short["hrv"]["usual"] is None
    full = {m["id"]: m for m in build(library_of(days=200), TODAY)["block"]["measures"]}
    assert full["load"]["usual"] == pytest.approx(full["load"]["current"], rel=0.1)
    assert full["load"]["trend"] is None and full["hrv"]["trend"] == "steady"
    assert full["load"]["last_year"] is None


def test_focus_is_short_and_sleep_advice_follows_the_average():
    inputs = library_of()
    for night in inputs.nights.values():
        night.sleep_s = 6 * 3600
    items = build(inputs, TODAY)["focus"]
    assert len(items) <= 3
    assert items[0]["id"] == "sleep" and "6.0 hours" in items[0]["detail"]


def store(library, dataset, day, body):
    with library.db.connect() as db:
        db.execute(
            "INSERT INTO garmin_data VALUES (?,?,?,?,?,?)",
            (
                dataset,
                window_start(day).isoformat(),
                200,
                gzip.compress(json.dumps(body).encode()),
                "2026-06-15",
                1,
            ),
        )


def test_resting_heart_rate_without_recorded_sleep_is_ignored(library):
    asleep, awake = window_start(TODAY), window_start(TODAY) + timedelta(days=1)
    begin = datetime(asleep.year, asleep.month, asleep.day, tzinfo=UTC) - timedelta(minutes=30)
    store(
        library,
        "daily-summaries",
        TODAY,
        {
            "data": [
                {"calendarDate": asleep.isoformat(), "heartRate": {"restingValue": 50}},
                {"calendarDate": awake.isoformat(), "heartRate": {"restingValue": 64}},
            ]
        },
    )
    store(
        library,
        "sleep-summaries",
        TODAY,
        [
            {
                "calendarDate": asleep.isoformat(),
                "sleepTimeSeconds": 25200,
                "sleepStartTimestampLocal": begin.timestamp() * 1000,
            },
            {"calendarDate": awake.isoformat(), "sleepTimeSeconds": None},
            "junk",
        ],
    )
    store(
        library,
        "hrv-summaries",
        TODAY,
        {"hrvSummaries": [{"calendarDate": asleep.isoformat(), "lastNightAvg": 55}]},
    )
    store(
        library,
        "vo2-max",
        TODAY,
        [
            {
                "generic": {"calendarDate": asleep.isoformat(), "vo2MaxPreciseValue": 49.5},
                "cycling": None,
            },
            {"generic": None},
        ],
    )
    nights, fitness = read_garmin(library.db, TODAY)
    assert nights == {asleep: Night(sleep_s=25200, bed_min=330, hrv=55, rhr=50)}
    assert fitness == {asleep: 49.5}


def test_api_reports_capability_and_validates(tmp_path):
    with TestClient(create_app(Settings(tmp_path / "library"))) as client:
        assert "insights" in client.get("/api/capabilities").json()["features"]
        result = client.get("/api/insights?tz=America/Denver&as_of=2026-06-14").json()
        assert result["as_of"] == "2026-06-14" and result["timezone"] == "America/Denver"
        assert result["today"]["state"] == "unknown"
        assert client.get("/api/insights?tz=Nowhere").status_code == 422
        assert client.get("/api/insights?as_of=nope").status_code == 422


def test_result_is_plain_finite_json():
    text = json.dumps(build(library_of(), TODAY), allow_nan=False)
    assert math.isfinite(json.loads(text)["week"]["high"])
