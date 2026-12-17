from datetime import UTC, datetime, timedelta
from math import cos, radians

import pytest

from skrita.config import Settings
from skrita.library import Library
from skrita.models import Activity, Sample


@pytest.fixture
def library(tmp_path):
    return Library(Settings(tmp_path / "library"))


def track(coords=None, step_s=1, sport="cycling", shift_s=0):
    coords = coords or [(i * 5, 0) for i in range(301)]
    start = datetime(2026, 1, 1, 12, tzinfo=UTC) + timedelta(seconds=shift_s)
    samples = [
        Sample(
            time=start + timedelta(seconds=i * step_s),
            latitude=40 + y / 111195,
            longitude=-105 + x / (111195 * cos(radians(40))),
            heart_rate_bpm=140,
            power_w=200,
            cadence_rpm=85,
        )
        for i, (x, y) in enumerate(coords)
    ]
    return Activity(
        name="Synthetic test course",
        sport=sport,
        source_format="test",
        parser_version="test",
        start=samples[0].time,
        end=samples[-1].time,
        samples=samples,
    )


def gpx_bytes(activity=None):
    activity = activity or track()
    points = []
    for p in activity.samples:
        time = f"<time>{p.time.isoformat()}</time>" if p.time else ""
        hr = f"<hr>{p.heart_rate_bpm}</hr>" if p.heart_rate_bpm is not None else ""
        power = f"<power>{p.power_w}</power>" if p.power_w is not None else ""
        points.append(
            f'<trkpt lat="{p.latitude}" lon="{p.longitude}">{time}<extensions>{hr}{power}</extensions></trkpt>'
        )
    return (
        f'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Synthetic test course</name>'
        f"<type>{activity.sport}</type><trkseg>{''.join(points)}</trkseg></trk></gpx>"
    ).encode()


def fit_bytes(
    sessions=1,
    stale_session_timestamp=False,
    saved_delay_s=0,
    session_timestamp=None,
    records=True,
    elapsed_s=60,
    pre_start_record_s=None,
    clock_jump_s=0,
):
    """stale_session_timestamp mimics Garmin files whose session/lap/activity timestamp
    equals start_time instead of the end of the activity. saved_delay_s mimics a summary
    written after the last record; session_timestamp overrides it (e.g. corrupt values).
    elapsed_s below 60 mimics devices whose elapsed total omits part of the recording
    (observed in alpine skiing); pre_start_record_s adds a record before start_time.
    clock_jump_s moves the device clock forward between samples 30 and 31."""
    from garmin_fit_sdk import Encoder, Profile

    encoder = Encoder()
    start = datetime(2026, 1, 1, 12, tzinfo=UTC)
    encoder.on_mesg(
        Profile["mesg_num"]["FILE_ID"],
        {"type": "activity", "manufacturer": "development", "product": 1, "time_created": start},
    )
    for session in range(sessions):
        begin = start + timedelta(seconds=session * 120)
        encoder.on_mesg(
            Profile["mesg_num"]["EVENT"],
            {"timestamp": begin, "event": "timer", "event_type": "start"},
        )
        if pre_start_record_s is not None:
            encoder.on_mesg(
                Profile["mesg_num"]["RECORD"],
                {"timestamp": begin - timedelta(seconds=pre_start_record_s), "distance": 0},
            )
        for i in range(61 if records else 0):
            encoder.on_mesg(
                Profile["mesg_num"]["RECORD"],
                {
                    "timestamp": begin + timedelta(seconds=i + (clock_jump_s if i > 30 else 0)),
                    "position_lat": int(40 / 180 * 2**31),
                    "position_long": int((-105 + i * 0.00005) / 180 * 2**31),
                    "distance": i * 5,
                    "heart_rate": 140,
                    "power": 200 if i < 30 else 0,
                    "enhanced_altitude": 1600 + i / 10,
                },
            )
        end = begin + timedelta(seconds=60 + clock_jump_s)
        if records:
            encoder.on_mesg(
                Profile["mesg_num"]["EVENT"],
                {"timestamp": end, "event": "timer", "event_type": "stop_all"},
            )
        saved = begin if stale_session_timestamp else end + timedelta(seconds=saved_delay_s)
        saved = session_timestamp or saved
        encoder.on_mesg(
            Profile["mesg_num"]["LAP"],
            {
                "start_time": begin,
                "timestamp": saved,
                "total_elapsed_time": elapsed_s,
                "total_timer_time": 60,
                "total_distance": 300,
            },
        )
        encoder.on_mesg(
            Profile["mesg_num"]["SESSION"],
            {
                "start_time": begin,
                "timestamp": saved,
                "sport": "cycling",
                "total_elapsed_time": elapsed_s,
                "total_timer_time": 60,
                "total_distance": 300,
                "first_lap_index": session,
                "num_laps": 1,
            },
        )
    return bytes(encoder.close())
