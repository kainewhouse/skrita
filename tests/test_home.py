"""Home cards and progress ranges (home method 1.0.0) on synthetic data only."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from skrita import home
from skrita.api import create_app
from skrita.config import Settings
from skrita.demo import seed_home
from skrita.home import Row
from skrita.training import TrainingPlan


def row(
    day: date,
    id_: str = "a",
    sport: str = "running",
    distance=1000.0,
    gain=10.0,
    moving=600.0,
    elapsed=700.0,
    training="scored",
    load=10.0,
    zones=(60.0, 0.0, 0.0, 0.0, 0.0),
):
    start = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    return Row(
        id=id_,
        name=f"Synthetic {id_}",
        sport=sport,
        start=start,
        day=day,
        training_day=day,
        distance_m=distance,
        elevation_gain_m=gain,
        moving_time_s=moving,
        elapsed_s=elapsed,
        analyzed=distance is not None,
        training=training,
        load=load if training == "scored" else None,
        zone_seconds=zones if training != "pending" else None,
        below_zone_seconds=0.0 if training != "pending" else None,
    )


def test_weeks_start_monday_and_months_clamp():
    assert home.week_start(date(2026, 12, 9)) == date(2026, 12, 7)  # Wednesday
    assert home.week_start(date(2026, 12, 7)) == date(2026, 12, 7)
    assert home.week_start(date(2026, 12, 13)) == date(2026, 12, 7)  # Sunday
    assert home.add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
    assert home.add_months(date(2024, 3, 31), -1) == date(2024, 2, 29)
    assert home.add_months(date(2026, 1, 15), -3) == date(2025, 10, 15)


def test_range_windows_and_prior_equal_ranges():
    as_of = date(2026, 12, 9)
    assert home.range_window("7D", as_of) == (
        date(2026, 12, 3),
        as_of,
        date(2026, 11, 26),
        date(2026, 12, 2),
    )
    start, end, prior_start, prior_end = home.range_window("1M", as_of)
    assert start == date(2026, 11, 10)
    assert (end - start) == (prior_end - prior_start)
    assert prior_end == date(2026, 11, 9)
    assert home.range_window("1Y", as_of)[0] == date(2025, 12, 10)
    # YTD compares with the same calendar span of the previous year.
    assert home.range_window("YTD", as_of) == (
        date(2026, 1, 1),
        as_of,
        date(2025, 1, 1),
        date(2025, 12, 9),
    )
    assert home.range_window("YTD", date(2028, 2, 29))[3] == date(2027, 2, 28)
    with pytest.raises(ValueError):
        home.range_window("2W", as_of)


def test_weekly_buckets_are_clipped_to_the_window():
    buckets = home.buckets(date(2026, 12, 3), date(2026, 12, 9), weekly=True)
    assert buckets == [
        (date(2026, 12, 3), date(2026, 12, 6)),
        (date(2026, 12, 7), date(2026, 12, 9)),
    ]
    assert len(home.buckets(date(2026, 12, 3), date(2026, 12, 9), weekly=False)) == 7


def test_percent_change_and_percentile():
    assert home.change_pct(150, 100) == 50
    assert home.change_pct(0, 0) is None
    assert home.change_pct(5, 0) is None
    assert home.percentile([0, 10, 20, 30], 0.25) == pytest.approx(7.5)
    assert home.percentile([0, 10, 20, 30], 0.75) == pytest.approx(22.5)
    assert home.percentile([4], 0.25) == 4


def test_streak_current_week_cannot_break_until_it_ends():
    as_of = date(2026, 12, 9)  # week of Dec 7
    weeks = [date(2026, 11, 16), date(2026, 11, 23), date(2026, 11, 30)]
    rows = [row(w + timedelta(days=1), id_=str(i)) for i, w in enumerate(weeks)]
    result = home.streak(rows, as_of)
    assert result["current_weeks"] == 3
    assert result["current_includes_this_week"] is False
    rows.append(row(date(2026, 12, 8), id_="now"))
    result = home.streak(rows, as_of)
    assert result["current_weeks"] == 4
    assert result["current_includes_this_week"] is True
    assert result["current_start"] == "2026-11-16"
    # Two weeks without activity break it; the longest run is kept.
    assert home.streak(rows[:3], date(2026, 12, 16))["current_weeks"] == 0
    assert home.streak(rows[:3], date(2026, 12, 16))["longest_weeks"] == 3
    # Activities after as_of are ignored.
    assert home.streak(rows, date(2026, 12, 6))["current_weeks"] == 3


def test_streak_longest_tie_prefers_recent_run():
    rows = [
        row(d) for d in (date(2026, 1, 6), date(2026, 1, 13), date(2026, 3, 3), date(2026, 3, 10))
    ]
    result = home.streak(rows, date(2026, 6, 1))
    assert result["longest_weeks"] == 2
    assert result["longest_start"] == "2026-03-02"
    assert [r["weeks"] for r in result["runs"]] == [2, 2]
    assert result["runs"][0]["start"] == "2026-03-02"


def test_totals_report_missing_values_instead_of_zero():
    result = home.totals([row(date(2026, 1, 1)), row(date(2026, 1, 2), distance=None, moving=None)])
    assert result["count"] == 2
    assert result["distance_m"] == 1000
    assert result["missing"] == {"distance_m": 1, "elevation_gain_m": 0, "moving_time_s": 1}


def test_usual_range_band_from_previous_complete_weeks():
    as_of = date(2026, 12, 9)
    current = home.week_start(as_of)
    rows = [
        row(current - timedelta(days=7 * k - 1), id_=f"w{k}", load=10.0 * k) for k in range(1, 13)
    ]
    rows.append(row(as_of, id_="now", load=5.0))
    result = home.weekly_load(rows, as_of)
    values = [10.0 * k for k in range(1, 13)]
    assert result["band"]["weeks_used"] == 12
    assert result["band"]["low"] == pytest.approx(home.percentile(values, 0.25))
    assert result["band"]["high"] == pytest.approx(home.percentile(values, 0.75))
    assert result["status"] == "below"
    assert result["this_week"]["total"] == 5
    assert result["last_week"]["total"] == 10
    assert result["this_week_cumulative"] == [0, 0, 5, None, None, None, None]
    assert len(result["weeks"]) == 12 and result["weeks"][-1]["start"] == current.isoformat()
    assert result["label"] == "Skrita HRR zone load"


def test_band_excludes_pending_weeks_counts_rest_weeks_and_needs_history():
    as_of = date(2026, 12, 9)
    current = home.week_start(as_of)
    # Only three weeks of history: not enough for a band.
    short = [row(current - timedelta(days=7 * k), id_=str(k)) for k in range(1, 4)]
    result = home.weekly_load(short, as_of)
    assert result["band"] is None and result["band_reason"] == "insufficient_history"
    assert result["status"] == "unknown"
    # Five weeks back; two rest weeks count as zero, a pending week is excluded.
    rows = [
        row(current - timedelta(days=35), id_="first", load=50.0),
        row(current - timedelta(days=28), id_="pending", training="pending"),
        row(current - timedelta(days=7), id_="last", load=30.0),
    ]
    band = home.weekly_load(rows, as_of)["band"]
    assert band["weeks_used"] == 4  # weeks 5, 3, 2, 1 back; week 4 is pending
    assert band["low"] == pytest.approx(home.percentile([50, 0, 0, 30], 0.25))
    unscored = [
        row(current - timedelta(days=7 * k), id_=str(k), training="unscored") for k in range(1, 6)
    ]
    result = home.weekly_load(unscored, as_of)
    assert result["band"] is None and result["band_reason"] == "no_scored_activities"
    assert result["last_week"]["unscored"] == 1


def test_zones_monthly_and_training_log():
    as_of = date(2026, 3, 31)
    rows = [
        row(date(2026, 3, 30), id_="z", zones=(0.0, 100.0, 0.0, 0.0, 0.0)),
        row(date(2026, 3, 15), id_="p", training="pending"),
        row(date(2026, 2, 20), id_="prior", zones=(0.0, 40.0, 0.0, 0.0, 0.0)),
        row(date(2026, 2, 28), id_="feb", distance=500.0),
    ]
    zones = home.zone_summary(rows, as_of)
    assert zones["zone_seconds"] == [0, 100, 0, 0, 0]
    assert zones["prior_zone_seconds"] == [60, 40, 0, 0, 0]  # includes the Feb 28 default
    assert zones["top_zone"] == 2 and zones["top_zone_change_s"] == 60
    assert zones["activity_count"] == 1 and zones["excluded_count"] == 1
    months = home.monthly(rows, as_of)
    assert months["same_day"] == "2026-02-28"  # March 31 clamps to February's length
    assert months["this_month"]["days"][-1]["count"] == 2
    assert months["this_month"]["days"][14]["distance_m"] == 1000
    assert len(months["last_month"]["days"]) == 28
    assert months["last_month"]["days"][-1]["distance_m"] == 1500
    assert months["last_month_totals"]["count"] == 2
    many = [row(date(2026, 3, 30), id_=f"m{i}") for i in range(45)]
    week = home.log_week(many + [row(date(2026, 3, 31), id_="x", moving=None)], date(2026, 3, 30))
    assert week["truncated"] == 6
    assert sum(len(d["activities"]) for d in week["days"]) == 40


def test_fitness_reuses_training_series():
    plan = TrainingPlan(timezone="UTC")
    rows = [row(date(2026, 1, 1) + timedelta(days=k), id_=str(k), load=42.0) for k in range(100)]
    result = home.fitness(rows, date(2026, 4, 10), plan)
    assert len(result["days"]) == 90
    assert result["current"] == pytest.approx(result["days"][-1]["fitness"])
    assert result["change_30_days"] == pytest.approx(
        result["days"][-1]["fitness"] - result["days"][-31]["fitness"]
    )
    assert result["current"] > 0


@pytest.fixture
def seeded(tmp_path):
    app = create_app(Settings(tmp_path / "library"))
    seed_home(app.state.library, date(2026, 4, 15), weeks=8)
    return app


def test_home_and_progress_api_use_stored_results_only(seeded, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Home cards must not read canonical streams")

    monkeypatch.setattr(seeded.state.library.archive, "read_activity", forbidden)
    client = TestClient(seeded)
    assert "home_cards" in client.get("/api/capabilities").json()["features"]
    params = {"tz": "America/Denver", "as_of": "2026-04-15"}
    body = client.get("/api/home", params=params).json()
    assert body["version"] == "1.0.0"
    assert body["week_start"] == "monday"
    assert body["this_week"]["start"] == "2026-04-13"
    assert len(body["this_week"]["weeks"]) == 12
    assert body["this_week"]["totals"]["count"] == 1
    assert body["streak"]["current_weeks"] == 3  # rest week four weeks earlier
    assert body["streak"]["longest_weeks"] == 4
    assert body["weekly_load"]["label"] == "Skrita HRR zone load"
    assert body["weekly_load"]["band"]["weeks_used"] == 7
    assert sum(body["zones"]["zone_seconds"]) > 0
    assert body["best_efforts"]["ranking"] == "current_library"
    assert 0 < len(body["best_efforts"]["items"]) <= 5
    assert body["fitness"]["current"] > 0
    assert {s["sport"] for s in body["sports"]} == {
        "running",
        "cycling",
        "hiking",
        "cross_country_skiing",
    }
    running = client.get("/api/home", params=params | {"sport": "running"}).json()
    assert running["sport"] == "running"
    assert all(e["sport"] == "running" for e in running["best_efforts"]["items"])
    assert running["activity_count"] < body["activity_count"]
    for range_ in home.RANGES:
        progress = client.get("/api/progress", params=params | {"range": range_}).json()
        assert progress["range"] == range_
        assert progress["totals"]["count"] == sum(b["count"] for b in progress["buckets"])
        assert set(progress["change_pct"]) == {
            "count",
            "distance_m",
            "elevation_gain_m",
            "moving_time_s",
        }
    seven = client.get("/api/progress", params=params | {"range": "7D"}).json()
    assert seven["bucket"] == "day" and len(seven["buckets"]) == 7
    long = client.get("/api/progress", params=params | {"range": "3Y"}).json()
    assert long["bucket"] == "month" and len(long["buckets"]) <= 37
    all_time = client.get("/api/progress", params=params | {"range": "ALL"}).json()
    assert all_time["prior_totals"]["count"] == 0
    assert all_time["change_pct"]["count"] is None
    assert client.get("/api/progress", params=params | {"range": "2W"}).status_code == 422
    assert client.get("/api/home", params={"tz": "Mars/Base"}).status_code == 422
    assert client.get("/api/home", params={"as_of": "1900-01-01"}).status_code == 422


def test_home_excludes_deleted_and_counts_pending_analysis(seeded):
    client = TestClient(seeded)
    params = {"tz": "America/Denver", "as_of": "2026-04-15"}
    before = client.get("/api/home", params=params).json()
    library = seeded.state.library
    newest = library.list_activities(1)[0]
    library.delete_activity(newest["id"])
    after = client.get("/api/home", params=params).json()
    assert after["activity_count"] == before["activity_count"] - 1
    assert after["this_week"]["totals"]["count"] == 0
    with library.db.transaction() as c:
        c.execute("UPDATE activities SET analysis_json=NULL WHERE deleted_at IS NULL")
    pending = client.get("/api/home", params=params).json()
    assert pending["pending_analysis_count"] == pending["activity_count"]
    week = pending["this_week"]["weeks"][-2]
    assert week["count"] > 0 and week["distance_m"] == 0
    assert week["missing"]["distance_m"] == week["count"]


def test_local_week_assignment_follows_requested_timezone(tmp_path):
    from conftest import gpx_bytes, track

    from skrita.worker import Worker

    app = create_app(Settings(tmp_path / "library"))
    # 2026-01-05T03:00Z is Monday in UTC but Sunday evening in Denver.
    activity = track(
        shift_s=int(
            (
                datetime(2026, 1, 5, 3, tzinfo=UTC) - datetime(2026, 1, 1, 12, tzinfo=UTC)
            ).total_seconds()
        )
    )
    app.state.library.submit(gpx_bytes(activity), "synthetic.gpx")
    Worker(app.state.library).drain()
    client = TestClient(app)
    utc = client.get("/api/home", params={"tz": "UTC", "as_of": "2026-01-05"}).json()
    denver = client.get("/api/home", params={"tz": "America/Denver", "as_of": "2026-01-05"}).json()
    assert utc["this_week"]["totals"]["count"] == 1
    assert denver["this_week"]["totals"]["count"] == 0
    assert denver["training_log"]["last_week"]["days"][6]["activities"][0]["sport"] == "cycling"
