from datetime import date, timedelta

import pytest
from conftest import fit_bytes
from garmin_fit_sdk import Decoder, Encoder, Profile, Stream

from skrita.physiology import ftp_changes, read_thresholds, resting_profiles
from skrita.power import FtpProfile
from skrita.worker import Worker


def fit_with_thresholds(ftp=None, session_ftp=None, maximum=None, day=1):
    """Re-encode the synthetic recording with the watch's threshold settings added."""
    messages, errors = Decoder(Stream.from_byte_array(bytearray(fit_bytes()))).read(
        convert_datetimes_to_dates=False
    )
    assert not errors
    encoder = Encoder()
    numbers = Profile["mesg_num"]
    shift = (day - 1) * 86400
    if ftp or maximum:
        encoder.on_mesg(
            numbers["ZONES_TARGET"],
            {"functional_threshold_power": ftp or 0, "max_heart_rate": maximum or 0},
        )
    for key, rows in messages.items():
        if not key.endswith("_mesgs"):
            continue
        number = numbers.get(key[: -len("_mesgs")].upper())
        for row in rows:
            row = {k: v for k, v in row.items() if isinstance(k, str)}
            for name in ("timestamp", "start_time", "time_created"):
                if isinstance(row.get(name), int):
                    row[name] += shift
            if key == "session_mesgs" and session_ftp:
                row["threshold_power"] = session_ftp
            encoder.on_mesg(number, row)
    return bytes(encoder.close())


def test_reader_matches_the_sdk_and_prefers_zones_target():
    data = fit_with_thresholds(ftp=251, session_ftp=245, maximum=200)
    messages, _ = Decoder(Stream.from_byte_array(bytearray(data))).read()
    assert messages["zones_target_mesgs"][0]["functional_threshold_power"] == 251
    assert messages["session_mesgs"][0]["threshold_power"] == 245
    assert read_thresholds(data) == {"ftp_w": 251, "threshold_bpm": None, "maximum_bpm": 200}
    assert read_thresholds(fit_with_thresholds(session_ftp=230))["ftp_w"] == 230


def test_reader_ignores_absent_implausible_truncated_and_foreign_data():
    empty = {"ftp_w": None, "threshold_bpm": None, "maximum_bpm": None}
    assert read_thresholds(fit_bytes()) == empty
    assert read_thresholds(fit_with_thresholds(ftp=9))["ftp_w"] is None
    assert read_thresholds(b"") == read_thresholds(b"<gpx/>" * 10) == empty
    data = fit_with_thresholds(ftp=251)
    for cut in range(0, len(data), 7):
        read_thresholds(data[:cut])  # never raises


def test_ftp_is_dated_only_when_it_changes():
    day = date(2026, 1, 1)
    values = [(day, 240.0), (day, 250.0), (day + timedelta(days=3), 250.0)]
    values.append((day + timedelta(days=9), 245.0))
    assert [(p.effective_from, p.ftp_w) for p in ftp_changes(values, "cycling")] == [
        (day, 250),
        (day + timedelta(days=9), 245),
    ]


def test_resting_profiles_use_only_earlier_days_and_skip_thin_months():
    january = {date(2026, 1, d): 60.0 for d in range(1, 32)}
    january[date(2026, 1, 20)] = 95.0  # one bad night does not move a median
    march = {date(2026, 3, d): 52.0 for d in range(1, 7)}  # only six days
    april = {date(2026, 4, d): 55.0 for d in range(1, 30)}
    profiles = resting_profiles(january | march | april, 190, date(2026, 5, 2))
    assert [(p.effective_from, p.resting_bpm, p.maximum_bpm) for p in profiles] == [
        (date(2026, 2, 1), 60, 190),
        (date(2026, 5, 1), 55, 190),
    ]
    # Later data never changes an already published month.
    later = january | march | april | {date(2026, 5, d): 80.0 for d in range(1, 32)}
    assert resting_profiles(later, 190, date(2026, 6, 2))[:2] == profiles


def test_imported_thresholds_become_dated_settings_and_auto_keeps_manual_entries(library):
    worker = Worker(library)
    library.submit(fit_with_thresholds(ftp=240, day=1), "a.fit")
    library.submit(fit_with_thresholds(ftp=251, day=5), "b.fit")
    worker.drain()
    start = min(a["start"] for a in library.list_activities())[:10]
    first = date.fromisoformat(start)
    library.physiology.store_resting(
        {first + timedelta(days=n): 58.0 if n % 5 else None for n in range(40)}
    )
    today = first + timedelta(days=70)
    assert library.physiology.suggestion()["heart_rate"] == []  # no maximum was invented
    preview = library.physiology.suggestion(190, today)
    assert [p["ftp_w"] for p in preview["ftp"]["cycling"]] == [240, 251]
    assert library.power.settings()["revision"] == 0  # a preview saves nothing

    assert library.physiology.maybe_apply() is None  # off until the owner opts in
    result = library.physiology.apply(190, auto=True, today=today)
    assert result["power"]["changed"] and result["training"]["changed"] and result["auto"]
    assert library.training.settings()["plan"]["profiles"][0]["resting_bpm"] == 58
    again = library.physiology.apply(today=today)
    assert not again["power"]["changed"] and not again["training"]["changed"]

    library.power.set_ftp(FtpProfile(effective_from=first + timedelta(days=10), ftp_w=265))
    library.submit(fit_with_thresholds(ftp=255, day=20), "c.fit")
    worker.drain()
    library.physiology.apply(append_only=True, today=today)
    plan = library.power.settings()["plan"]["profiles"]
    assert [p["ftp_w"] for p in plan] == [240, 251, 265, 255]


@pytest.mark.parametrize("value", [0, 12, 250])
def test_implausible_resting_values_are_stored_as_missing(library, value):
    library.physiology.store_resting({date(2026, 1, 1): value})
    assert library.physiology.suggestion()["resting_days"] == 0
