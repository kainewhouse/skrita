from datetime import datetime, timedelta

from garmin_fit_sdk import Decoder, Stream

from skrita.models import Activity, Lap, Sample, TimerInterval, canonical_sport

from . import PARSER_VERSION, ParseError


def preferred(row: dict, primary: str, fallback: str):
    value = row.get(primary)
    return value if value is not None else row.get(fallback)


def degrees(value):
    return value * (180 / 2**31) if value is not None else None


MAX_ACTIVITY_S = 7 * 24 * 3600


def activity_bounds(
    start: datetime | None,
    elapsed: float | None,
    saved: datetime | None,
    samples: list[Sample],
    timer_events: list[dict],
    warnings: list[str],
    single_session: bool,
) -> tuple[datetime | None, datetime | None]:
    """Wall-clock bounds from recorded evidence: session start, timed records,
    timer events and the device elapsed total. See docs/ALGORITHMS.md."""
    evidence = [p.time for p in samples if isinstance(p.time, datetime)]
    evidence += [e["timestamp"] for e in timer_events if isinstance(e.get("timestamp"), datetime)]
    if start is not None:
        # A corrupt timestamp (observed: a session written a century late) must not
        # stretch the activity; it remains in the original and samples for diagnosis.
        window = timedelta(seconds=MAX_ACTIVITY_S)
        plausible = [t for t in [*evidence, saved] if t is not None and abs(t - start) <= window]
        if len(plausible) < len(evidence) + (saved is not None):
            warnings.append("implausible_timestamp_ignored")
        evidence = [t for t in evidence if t in plausible]
        saved = saved if saved in plausible else None
        if single_session and evidence:
            # Some devices (observed in alpine skiing) record before the session start.
            start = min(start, *evidence)
    candidates = list(evidence)
    if start is not None and elapsed and 0 < elapsed <= MAX_ACTIVITY_S:
        candidates.append(start + timedelta(seconds=elapsed))
    return start, max(candidates) if candidates else saved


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
    for index, session in enumerate(sessions):
        start = session.get("start_time")
        start = start if isinstance(start, datetime) else None
        elapsed = session.get("total_elapsed_time")
        saved = session.get("timestamp")
        saved = saved if isinstance(saved, datetime) else None
        # The session `timestamp` is when the summary was written, which can be long
        # after the last record (observed: minutes to hours later) or corrupt. It only
        # selects records in multi-session files; it never sets the activity end
        # unless nothing else bounds the session.
        window_end = saved
        if start is not None and elapsed:
            window_end = max(window_end or start, start + timedelta(seconds=elapsed))
        following = sessions[index + 1].get("start_time") if index + 1 < len(sessions) else None
        # A late or corrupt end must not swallow the next session's records; when it
        # is clipped, the next session's first record belongs only to that session.
        clipped = (
            isinstance(following, datetime)
            and window_end is not None
            and following >= (start or following)
            and window_end > following
        )
        if clipped:
            window_end = following

        def belongs(row: dict, start=start, end=window_end, clipped=clipped) -> bool:
            time = row.get("timestamp")
            if len(sessions) == 1:
                return True
            if not isinstance(time, datetime) or start is None or end is None:
                return False
            # An endpoint may bound both adjacent sessions. No interval is counted
            # twice; dropping it would discard the previous session's last interval.
            return start <= time < end if clipped else start <= time <= end

        if len(sessions) > 1 and (start is None or window_end is None):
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
        timer_events = [
            event
            for event in messages.get("event_mesgs", [])
            if event.get("event") == "timer" and belongs(event)
        ]
        warnings: list[str] = []
        start, end = activity_bounds(
            start, elapsed, saved, samples, timer_events, warnings, len(sessions) == 1
        )
        intervals, active = [], None
        for event in timer_events:
            time = event.get("timestamp")
            if not isinstance(time, datetime):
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
                warnings=warnings,
            )
        )
    return results
