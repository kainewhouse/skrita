from datetime import datetime, timedelta
from xml.etree.ElementTree import Element

from defusedxml.ElementTree import fromstring

from not_strava.models import Activity, Lap, Sample, canonical_sport

from . import PARSER_VERSION, ParseError


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def children(node: Element, name: str) -> list[Element]:
    return [child for child in node if local(child.tag) == name]


def child(node: Element, name: str) -> Element | None:
    return next(iter(children(node, name)), None)


def text(node: Element, name: str) -> str | None:
    found = child(node, name)
    return found.text.strip() if found is not None and found.text else None


def number(node: Element, name: str) -> float | None:
    value = text(node, name)
    return float(value) if value is not None else None


def timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def extension(node: Element, names: set[str]) -> float | None:
    # Search only extensions, so unrelated standard fields are never mistaken for sensors.
    ext = child(node, "extensions")
    if ext is None:
        ext = child(node, "Extensions")
    if ext is None:
        return None
    for item in ext.iter():
        if local(item.tag).lower() in names and item.text:
            return float(item.text)
    return None


def decode(data: bytes, suffix: str) -> list[Activity]:
    root = fromstring(data, forbid_dtd=True)
    if suffix == ".gpx" and local(root.tag) == "gpx":
        return gpx(root)
    if suffix == ".tcx" and local(root.tag) == "TrainingCenterDatabase":
        return tcx(root)
    raise ParseError("File extension and XML document type disagree")


def gpx(root: Element) -> list[Activity]:
    results = []
    for track in children(root, "trk") + children(root, "rte"):
        samples = []
        parts = children(track, "trkseg") if local(track.tag) == "trk" else [track]
        for part, group in enumerate(parts):
            points = children(group, "trkpt") + children(group, "rtept")
            for p in points:
                samples.append(
                    Sample(
                        time=timestamp(text(p, "time")),
                        latitude=float(p.attrib["lat"]),
                        longitude=float(p.attrib["lon"]),
                        altitude_m=number(p, "ele"),
                        heart_rate_bpm=extension(p, {"hr", "heartrate"}),
                        cadence_rpm=extension(p, {"cad", "cadence"}),
                        power_w=extension(p, {"power", "watts"}),
                        temperature_c=extension(p, {"atemp"}),
                        part=part,
                    )
                )
        if samples:
            results.append(
                Activity(
                    name=text(track, "name") or "GPX track",
                    sport=canonical_sport(text(track, "type")),
                    source_format="gpx",
                    parser_version=PARSER_VERSION,
                    samples=samples,
                )
            )
    return results


def tcx(root: Element) -> list[Activity]:
    results = []
    for source in (node for node in root.iter() if local(node.tag) == "Activity"):
        samples, laps = [], []
        part = 0
        for lap in children(source, "Lap"):
            start = timestamp(lap.attrib.get("StartTime"))
            timer = number(lap, "TotalTimeSeconds")
            # TCX TotalTimeSeconds is a source timer total, not proof of wall-clock end.
            lap_samples = []
            for track_index, track in enumerate(children(lap, "Track")):
                if track_index:
                    part += 1
                for p in children(track, "Trackpoint"):
                    position, hr = child(p, "Position"), child(p, "HeartRateBpm")
                    lap_samples.append(
                        Sample(
                            time=timestamp(text(p, "Time")),
                            latitude=number(position, "LatitudeDegrees")
                            if position is not None
                            else None,
                            longitude=number(position, "LongitudeDegrees")
                            if position is not None
                            else None,
                            altitude_m=number(p, "AltitudeMeters"),
                            distance_m=number(p, "DistanceMeters"),
                            heart_rate_bpm=number(hr, "Value") if hr is not None else None,
                            cadence_rpm=number(p, "Cadence"),
                            power_w=extension(p, {"watts"}),
                            speed_mps=extension(p, {"speed"}),
                            part=part,
                        )
                    )
            end = next((s.time for s in reversed(lap_samples) if s.time), None)
            # Only use the source duration to bound a trackless indoor activity.
            if end is None and start is not None and timer is not None:
                end = start + timedelta(seconds=timer)
            laps.append(
                Lap(start=start, end=end, timer_s=timer, distance_m=number(lap, "DistanceMeters"))
            )
            samples.extend(lap_samples)
        totals = {}
        if laps and all(lap.timer_s is not None for lap in laps):
            totals["timer_s"] = sum(lap.timer_s for lap in laps)
        if laps and all(lap.distance_m is not None for lap in laps):
            totals["distance_m"] = sum(lap.distance_m for lap in laps)
        results.append(
            Activity(
                name=text(source, "Id") or "TCX activity",
                sport=canonical_sport(source.attrib.get("Sport")),
                source_format="tcx",
                parser_version=PARSER_VERSION,
                start=laps[0].start if laps else None,
                end=laps[-1].end if laps else None,
                samples=samples,
                laps=laps,
                source_summary=totals,
            )
        )
    return results
