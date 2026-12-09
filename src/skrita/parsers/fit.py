from datetime import datetime, timedelta

from garmin_fit_sdk import Decoder, Stream

from skrita.models import Activity, Lap, Sample, TimerInterval, canonical_sport

from . import PARSER_VERSION, ParseError


def preferred(row: dict, primary: str, fallback: str):
    value = row.get(primary)
    return value if value is not None else row.get(fallback)


def degrees(value):
    return value * (180 / 2**31) if value is not None else None


def decode(data: bytes, suffix: str = ".fit") -> list[Activity]:
    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    if not decoder.is_fit():
        raise ParseError("Invalid FIT header")
    messages, errors = decoder.read(enable_crc_check=True)
    if errors:
        raise ParseError("FIT integrity/decoding failure; original retained for inspection")
    file_ids = messages.get("file_id_mesgs", [])
    if file_ids and file_ids[0].get("type") != "activity":
        raise ParseError("FIT file is not an activity recording")
    records = messages.get("record_mesgs", [])
    sessions = messages.get("session_mesgs", [])
    if not sessions and not records:
        raise ParseError("FIT contains no sessions or samples")
    if not sessions:
        sessions = [{}]
    results = []
    for _index, session in enumerate(sessions):
        start = session.get("start_time")
        end = session.get("timestamp")
        # Some devices write a session timestamp equal to start_time. Widen the end
        # bound using the session's own elapsed time so the bounds are never shorter.
        elapsed = session.get("total_elapsed_time")
        if isinstance(start, datetime) and isinstance(end, datetime) and elapsed:
            end = max(end, start + timedelta(seconds=elapsed))

        def belongs(row: dict, start=start, end=end) -> bool:
            time = row.get("timestamp")
            if len(sessions) == 1:
                return True
            if not isinstance(time, datetime) or start is None or end is None:
                return False
            # An endpoint may bound both adjacent sessions. No interval is counted
            # twice; dropping it would discard the previous session's last interval.
            return start <= time <= end

        if len(sessions) > 1 and (start is None or end is None):
            raise ParseError("Multi-session FIT lacks unambiguous session boundaries")
        samples = []
        for r in filter(belongs, records):
            cadence = r.get("cadence")
            if cadence is not None:
                cadence += r.get("fractional_cadence") or 0
            samples.append(
                Sample(
                    time=r.get("timestamp"),
                    latitude=degrees(r.get("position_lat")),
                    longitude=degrees(r.get("position_long")),
                    altitude_m=preferred(r, "enhanced_altitude", "altitude"),
                    speed_mps=preferred(r, "enhanced_speed", "speed"),
                    distance_m=r.get("distance"),
                    heart_rate_bpm=r.get("heart_rate"),
                    power_w=r.get("power"),
                    cadence_rpm=cadence,
                    temperature_c=r.get("temperature"),
                )
            )
        first_lap = session.get("first_lap_index")
        count = session.get("num_laps")
        all_laps = messages.get("lap_mesgs", [])
        raw_laps = (
            all_laps[first_lap : first_lap + count]
            if first_lap is not None and count is not None
            else list(filter(belongs, all_laps))
        )
        laps = [
            Lap(
                start=r.get("start_time"),
                end=r.get("timestamp"),
                elapsed_s=r.get("total_elapsed_time"),
                timer_s=r.get("total_timer_time"),
                distance_m=r.get("total_distance"),
            )
            for r in raw_laps
        ]
        intervals, active = [], None
        for event in messages.get("event_mesgs", []):
            time = event.get("timestamp")
            if event.get("event") != "timer" or time is None:
                continue
            if start and time < start or end and time > end:
                continue
            if event.get("event_type") == "start":
                if active is None:
                    active = time
            elif str(event.get("event_type", "")).startswith("stop") and active is not None:
                if time > active:
                    intervals.append(TimerInterval(start=active, end=time))
                active = None
        if active is not None and end and end > active:
            intervals.append(TimerInterval(start=active, end=end))
        mapping = {
            "total_distance": "distance_m",
            "total_timer_time": "timer_s",
            "total_elapsed_time": "elapsed_s",
            "total_ascent": "ascent_m",
            "total_descent": "descent_m",
            "avg_heart_rate": "avg_heart_rate_bpm",
            "avg_power": "avg_power_w",
            "total_calories": "calories_kcal",
        }
        summary = {
            target: session[source]
            for source, target in mapping.items()
            if session.get(source) is not None
        }
        sport, sub_sport = session.get("sport"), session.get("sub_sport")
        results.append(
            Activity(
                name=f"{sport or 'FIT'} activity",
                sport=canonical_sport(sport, sub_sport),
                sub_sport=sub_sport,
                source_format="fit",
                parser_version=PARSER_VERSION,
                start=start,
                end=end,
                samples=samples,
                laps=laps,
                timer_intervals=intervals,
                source_summary=summary,
            )
        )
    return results
