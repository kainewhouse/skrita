from datetime import UTC, datetime

import pytest
from conftest import fit_bytes, gpx_bytes

from skrita.parsers import ParseError, parse


def test_gpx_sensor_extensions_and_utc():
    (activity,) = parse(gpx_bytes(), "ride.gpx")
    assert len(activity.samples) == 301
    assert activity.samples[0].heart_rate_bpm == 140
    assert activity.samples[0].power_w == 200
    assert activity.start.utcoffset().total_seconds() == 0
    assert activity.sport == "cycling"


def test_geometry_only_and_track_breaks():
    raw = b'<gpx><trk><trkseg><trkpt lat="40" lon="-105"/></trkseg><trkseg><trkpt lat="40.1" lon="-105"/></trkseg></trk></gpx>'
    (activity,) = parse(raw, "route.gpx")
    assert activity.start is None
    assert activity.samples[1].part == 1
    assert "geometry_only" in activity.warnings


@pytest.mark.parametrize(
    "raw",
    [
        b"not XML",
        b'<!DOCTYPE x [<!ENTITY bomb "oops">]><gpx>&bomb;</gpx>',
        b'<gpx><trk><trkseg><trkpt lat="nan" lon="0"/></trkseg></trk></gpx>',
    ],
)
def test_invalid_xml_fails_closed(raw):
    with pytest.raises(ParseError):
        parse(raw, "bad.gpx")


def test_naive_timestamp_rejected():
    with pytest.raises(ParseError):
        parse(
            b'<gpx><trk><trkseg><trkpt lat="0" lon="0"><time>2026-01-01T12:00:00</time></trkpt></trkseg></trk></gpx>',
            "bad.gpx",
        )


def test_real_binary_fit_and_multisession():
    activities = parse(fit_bytes(2), "triathlon.fit")
    assert len(activities) == 2
    assert all(len(a.samples) == 61 for a in activities)
    assert all(a.source_summary["distance_m"] == 300 for a in activities)
    assert activities[0].samples[0].latitude == pytest.approx(40, abs=0.000001)
    assert activities[0].samples[-1].power_w == 0
    assert len(activities[1].laps) == 1
    assert len(activities[0].timer_intervals) == 1
    assert activities[1].session_index == 1


def test_fit_session_timestamp_equal_to_start_uses_elapsed_bound():
    from skrita.analysis import analyze

    (activity,) = parse(fit_bytes(stale_session_timestamp=True), "stale.fit")
    assert (activity.end - activity.start).total_seconds() == 60
    assert len(activity.samples) == 61
    assert len(activity.timer_intervals) == 1
    result = analyze(activity)
    assert "invalid_timer_total" not in result.warnings
    assert result.metrics["elapsed_s"].value == 60


def test_fit_session_saved_after_last_record_does_not_extend_elapsed():
    from skrita.analysis import analyze

    # Devices write the session timestamp when the summary is saved, which can be
    # long after the timer stopped. Elapsed ends at the recorded evidence.
    (activity,) = parse(fit_bytes(saved_delay_s=2 * 3600), "saved-late.fit")
    assert (activity.end - activity.start).total_seconds() == 60
    assert analyze(activity).metrics["elapsed_s"].value == 60


def test_fit_corrupt_session_timestamp_fails_safe():
    from skrita.analysis import analyze

    corrupt = datetime(2100, 1, 1, tzinfo=UTC)
    (activity,) = parse(fit_bytes(session_timestamp=corrupt, records=False), "manual.fit")
    assert "implausible_timestamp_ignored" in activity.warnings
    result = analyze(activity)
    assert result.metrics["elapsed_s"].value == 60
    assert result.metrics["distance_m"].method == "device_summary"


def test_fit_wall_clock_bounds_cover_records_outside_device_elapsed():
    from skrita.analysis import analyze

    # Observed in alpine skiing: the elapsed total omits lift time and a record
    # precedes start_time. Elapsed stays wall-clock; the device total is retained.
    data = fit_bytes(elapsed_s=40, pre_start_record_s=30, saved_delay_s=600)
    (activity,) = parse(data, "ski.fit")
    result = analyze(activity)
    assert result.metrics["elapsed_s"].value == 90
    assert result.metrics["device_elapsed_s"].value == 40


def test_fit_clock_jump_is_undone_only_when_the_device_total_confirms_it():
    # Observed twice in real files: the clock skips 2**16 - 1 s mid-recording.
    (activity,) = parse(fit_bytes(clock_jump_s=65535), "jump.fit")
    assert (activity.end - activity.start).total_seconds() == 60
    assert activity.warnings == ["clock_jump_corrected"]
    assert [(i.end - i.start).total_seconds() for i in activity.timer_intervals] == [60]
    times = [p.time for p in activity.samples]
    assert all((b - a).total_seconds() == 1 for a, b in zip(times, times[1:], strict=False))
    assert activity.laps[0].end == activity.end

    # A real pause of another length, or a total that includes the gap, stays.
    for options in (
        {"clock_jump_s": 60000},
        {"clock_jump_s": 65535, "elapsed_s": 65595},
        {"clock_jump_s": 65535, "sessions": 2},
    ):
        for kept in parse(fit_bytes(**options), "gap.fit"):
            assert "clock_jump_corrected" not in kept.warnings


def test_fit_multisession_late_save_stays_within_following_session():
    first, second = parse(fit_bytes(2, saved_delay_s=500), "multisport.fit")
    assert len(first.samples) == len(second.samples) == 61
    assert (first.end - first.start).total_seconds() == 60
    assert (second.end - second.start).total_seconds() == 60
    assert len(first.timer_intervals) == len(second.timer_intervals) == 1


def test_corrupt_fit_crc_rejected():
    data = bytearray(fit_bytes())
    data[-1] ^= 255
    with pytest.raises(ParseError):
        parse(bytes(data), "bad.fit")


def test_tcx_laps_without_gps():
    raw = b"""<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Biking">
    <Id>2026-01-01T12:00:00Z</Id><Lap StartTime="2026-01-01T12:00:00Z"><TotalTimeSeconds>60</TotalTimeSeconds><DistanceMeters>300</DistanceMeters>
    <Track><Trackpoint><Time>2026-01-01T12:00:00Z</Time><DistanceMeters>0</DistanceMeters><HeartRateBpm><Value>120</Value></HeartRateBpm><Extensions><TPX><Watts>0</Watts></TPX></Extensions></Trackpoint>
    <Trackpoint><Time>2026-01-01T12:01:00Z</Time><DistanceMeters>300</DistanceMeters></Trackpoint></Track></Lap></Activity></Activities></TrainingCenterDatabase>"""
    (activity,) = parse(raw, "indoor.tcx")
    assert activity.sport == "cycling"
    assert activity.samples[0].latitude is None
    assert activity.samples[0].power_w == 0
    assert activity.source_summary["timer_s"] == 60
    assert len(activity.laps) == 1
