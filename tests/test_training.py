from datetime import date, timedelta

import pytest
from conftest import gpx_bytes, track

import skrita.training_store as training_store
from skrita.backup import backup_library, restore_library
from skrita.config import Settings
from skrita.library import Library
from skrita.metadata import ConflictError, MetadataPatch
from skrita.models import TimerInterval
from skrita.training import (
    HeartRateProfile,
    TrainingPlan,
    TrainingSettingsInput,
    calculate_load,
    daily_series,
)
from skrita.worker import Worker


def plan(**changes):
    return TrainingPlan(
        profiles=[
            HeartRateProfile(effective_from=date(2026, 1, 1), resting_bpm=60, maximum_bpm=160)
        ],
        **changes,
    )


def test_training_all_history_uses_first_dated_entry():
    start = date(2014, 1, 1)
    end = date(2026, 1, 1)
    result = daily_series([(None, None), (start, 42)], None, end, plan())
    assert result["days"][0]["date"] == start.isoformat()
    assert result["days"][-1]["date"] == end.isoformat()
    assert result["undated_activity_count"] == 1


def activity_with_hr(values, step_s=10):
    activity = track(coords=[(i * 5, 0) for i in range(len(values) + 1)], step_s=step_s)
    for sample, value in zip(activity.samples, [*values, None], strict=True):
        sample.heart_rate_bpm = value
    return activity


def test_exact_zone_boundaries_below_zone_and_above_maximum():
    activity = activity_with_hr([109, 110, 120, 130, 140, 150, 170, 60])
    result = calculate_load(activity, plan())
    assert result.zone_seconds == [10, 10, 10, 10, 20]
    assert result.below_zone_seconds == 20
    assert result.above_maximum_seconds == 10
    assert result.valid_hr_seconds == 80
    assert result.coverage == 1
    assert result.load == pytest.approx(200 / 60)
    assert "heart_rate_above_configured_maximum" in result.warnings
    assert result.profile_from == date(2026, 1, 1)


def test_missing_zero_low_coverage_and_valid_zero_load_are_distinct():
    assert calculate_load(activity_with_hr([None, 0, None]), plan()).load is None
    assert calculate_load(activity_with_hr([140, None, None]), plan()).load is None
    partial = calculate_load(activity_with_hr([140, None]), plan())
    assert partial.coverage == 0.5
    assert partial.load == pytest.approx(40 / 60)  # no doubling to guess missing exposure
    assert "partial_hr_coverage" in partial.warnings
    below = calculate_load(activity_with_hr([60, 90, 100]), plan())
    assert below.coverage == 1 and below.load == 0
    assert calculate_load(activity_with_hr([140]), TrainingPlan()).load is None


def test_timer_intersection_merged_events_and_unknown_pause_locations():
    activity = activity_with_hr([140, 140, 140])
    start = activity.start
    activity.timer_intervals = [
        TimerInterval(start=start + timedelta(seconds=5), end=start + timedelta(seconds=15)),
        TimerInterval(start=start + timedelta(seconds=10), end=start + timedelta(seconds=20)),
    ]
    result = calculate_load(activity, plan())
    assert result.denominator_seconds == 15
    assert result.valid_hr_seconds == 15
    assert result.load == 1
    activity.timer_intervals = []
    activity.source_summary["timer_s"] = 15
    result = calculate_load(activity, plan())
    assert result.load is None
    assert "unlocated_timer_pauses" in result.warnings


def test_gaps_track_parts_and_nonmonotonic_time_do_not_inflate_load():
    activity = activity_with_hr([140, 140, 140])
    activity.samples[1].part = 1
    assert calculate_load(activity, plan()).coverage == pytest.approx(1 / 3)
    assert calculate_load(activity, plan()).load is None
    activity = activity_with_hr([140, 140], step_s=31)
    assert calculate_load(activity, plan()).coverage == 0
    activity = activity_with_hr([140, 140, 140])
    activity.samples[2].time = activity.samples[0].time
    assert calculate_load(activity, plan()).load is None
    assert "invalid_sample_timestamps" in calculate_load(activity, plan()).warnings


def test_effective_dates_follow_reporting_timezone_not_utc():
    activity = activity_with_hr([140])
    offset = timedelta(hours=-11, minutes=-30)
    activity.start += offset
    activity.end += offset
    for sample in activity.samples:
        sample.time += offset
    result = calculate_load(activity, plan(timezone="America/Denver"))
    assert result.local_date == date(2025, 12, 31)
    assert result.load is None
    assert result.profile_from is None
    assert calculate_load(activity, plan(timezone="UTC")).load is not None


@pytest.mark.parametrize(
    "changes",
    [
        {"timezone": "No/SuchZone"},
        {"zone_weights": [1, 2, 3, 4, float("nan")]},
        {"zone_weights": [1, 2, 3, 4, 0]},
        {"zone_lower_bounds": [0.5, 0.5, 0.7, 0.8, 0.9]},
        {"fitness_days": 0},
        {"minimum_hr_coverage": 0},
    ],
)
def test_invalid_configuration_is_rejected(changes):
    with pytest.raises(ValueError):
        plan(**changes)


def test_profile_validation_and_no_silent_defaults():
    with pytest.raises(ValueError):
        HeartRateProfile(effective_from=date(2026, 1, 1), resting_bpm=180, maximum_bpm=170)
    with pytest.raises(ValueError):
        TrainingPlan(profiles=plan().profiles * 2)
    assert TrainingPlan().profiles == []


def test_daily_recursions_rest_warmup_and_prior_window_history():
    start = date(2026, 1, 1)
    entries = [(start, 42.0), (start + timedelta(days=2), 14.0)]
    series = daily_series(entries, start - timedelta(days=1), start + timedelta(days=3), plan())
    days = series["days"]
    assert days[0]["fitness"] is None
    assert days[1]["fitness"] == 1
    assert days[1]["fatigue"] == 6
    assert days[1]["form"] == 0
    assert days[2]["load"] == 0
    assert days[2]["form"] == -5
    assert "rest_day" in days[2]["flags"]
    assert days[2]["fitness"] == pytest.approx(41 / 42)
    window = daily_series(entries, start + timedelta(days=2), start + timedelta(days=3), plan())
    assert window["days"] == days[3:]
    later = daily_series(entries, start + timedelta(days=42), start + timedelta(days=42), plan())
    assert "warm_up" not in later["days"][0]["flags"]


def test_incomplete_days_carry_state_and_do_not_become_rest():
    start = date(2026, 1, 1)
    entries = [
        (start, 42.0),
        (start + timedelta(days=1), 10.0),
        (start + timedelta(days=1), None),
        (None, None),
    ]
    result = daily_series(entries, start, start + timedelta(days=2), plan())
    missing = result["days"][1]
    assert missing["load"] is None and missing["known_load"] == 10
    assert missing["fitness"] == 1 and missing["fatigue"] == 6
    assert missing["incomplete_activity_count"] == 1
    assert "rest_day" not in missing["flags"]
    assert "history_incomplete" in result["days"][2]["flags"]
    assert result["undated_activity_count"] == 1
    assert daily_series([], start, start, plan())["days"][0]["load"] is None
    with pytest.raises(ValueError):
        daily_series([], start, start - timedelta(days=1), plan())


def ingest(library):
    library.submit(gpx_bytes(), "synthetic.gpx")
    Worker(library).drain()
    return library.list_activities()[0]["id"]


def test_training_settings_revisions_queue_invalidation_and_backup(library, tmp_path):
    id_ = ingest(library)
    unknown = library.training.activity_result(id_)
    assert unknown["state"] == "ready" and unknown["result"]["load"] is None
    before = library.records()
    changed = library.training.update_settings(
        TrainingSettingsInput(expected_revision=0, plan=plan())
    )
    assert changed["queued"] == 1
    assert library.records() == before
    assert library.training.activity_result(id_)["state"] == "pending"
    pending = library.training.series(date(2026, 1, 1), date(2026, 1, 1))
    assert pending["days"][0]["load"] is None
    Worker(library).drain()
    result = library.training.activity_result(id_)
    assert result["result"]["load"] == 20  # 5 minutes in zone 4 at 140 bpm
    assert result["settings_revision"] == 1
    with pytest.raises(ConflictError):
        library.training.update_settings(TrainingSettingsInput(expected_revision=0, plan=plan()))
    assert not library.training.update_settings(
        TrainingSettingsInput(expected_revision=1, plan=plan())
    )["changed"]
    backup_library(library, tmp_path / "snapshot")
    restore_library(tmp_path / "snapshot", tmp_path / "restored")
    restored = Library(Settings(tmp_path / "restored"))
    assert restored.training.settings() == library.training.settings()
    assert restored.training.activity_result(id_) == result
    assert len(restored.training.history()) == 2


def test_stale_training_job_cannot_publish_across_settings_change(library, monkeypatch):
    id_ = ingest(library)
    calculate = training_store.calculate_load

    def change_settings(activity, settings):
        library.training.update_settings(TrainingSettingsInput(expected_revision=0, plan=plan()))
        return calculate(activity, settings)

    monkeypatch.setattr(training_store, "calculate_load", change_settings)
    library.training.calculate_activity(id_)
    assert library.training.activity_result(id_)["state"] == "pending"
    monkeypatch.setattr(training_store, "calculate_load", calculate)
    Worker(library).drain()
    assert library.training.activity_result(id_)["result"]["load"] == 20


def test_training_follows_metadata_reparse_and_tombstone(library):
    id_ = ingest(library)
    library.training.update_settings(TrainingSettingsInput(expected_revision=0, plan=plan()))
    Worker(library).drain()
    library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="running"))
    assert library.training.activity_result(id_)["state"] == "pending"
    Worker(library).drain()
    result = library.training.activity_result(id_)
    assert result["input"]["metadata_revision"] == 1
    day = date(2026, 1, 1)
    assert library.training.series(day, day, "running")["days"][0]["load"] == 20
    assert library.training.series(day, day, "cycling")["days"][0]["load"] is None
    library.delete_activity(id_)
    assert library.training.series(day, day)["days"][0]["load"] is None
    library.restore_activity(id_)
    library.reparse()
    Worker(library).drain()
    assert library.training.series(day, day)["days"][0]["load"] == 20
