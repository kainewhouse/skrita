"""Track export: pure functions from a canonical Activity to file bytes.

No I/O and no database access. Formats that need coordinates (GPX, KML, GeoJSON) raise
ExportUnavailable for an activity without any, instead of returning an empty file.
"""

import csv
import io
import json
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from skrita.models import Activity, Sample


class ExportUnavailable(ValueError):
    """The activity lacks the data this format requires."""


# format -> (media type, file extension)
FORMATS: dict[str, tuple[str, str]] = {
    "gpx": ("application/gpx+xml", "gpx"),
    "tcx": ("application/vnd.garmin.tcx+xml", "tcx"),
    "kml": ("application/vnd.google-earth.kml+xml", "kml"),
    "geojson": ("application/geo+json", "geojson"),
    "csv": ("text/csv; charset=utf-8", "csv"),
}

_XML_DECL = '<?xml version="1.0" encoding="UTF-8"?>\n'


def iso(value: datetime) -> str:
    value = value.astimezone(UTC)
    text = value.strftime("%Y-%m-%dT%H:%M:%S")
    if value.microsecond:
        text += f".{value.microsecond:06d}".rstrip("0")
    return text + "Z"


def num(value: float) -> str:
    return repr(float(value))


def whole(value: float) -> str:
    return str(int(round(value)))


def has_position(sample: Sample) -> bool:
    return sample.latitude is not None and sample.longitude is not None


def position_segments(activity: Activity) -> list[list[Sample]]:
    """Samples with coordinates, split at recording parts and where positions are missing."""
    segments: list[list[Sample]] = []
    current: list[Sample] = []
    part = None
    for sample in activity.samples:
        if not has_position(sample):
            if current:
                segments.append(current)
                current = []
            continue
        if current and sample.part != part:
            segments.append(current)
            current = []
        part = sample.part
        current.append(sample)
    if current:
        segments.append(current)
    return segments


def require_positions(activity: Activity, label: str) -> list[list[Sample]]:
    segments = position_segments(activity)
    if not segments:
        raise ExportUnavailable(
            f"This activity has no GPS coordinates, so {label} export is unavailable"
        )
    return segments


def to_gpx(activity: Activity) -> bytes:
    segments = require_positions(activity, "GPX")
    out = [
        _XML_DECL,
        '<gpx version="1.1" creator="Skrita" xmlns="http://www.topografix.com/GPX/1/1" '
        'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:schemaLocation="http://www.topografix.com/GPX/1/1 '
        "http://www.topografix.com/GPX/1/1/gpx.xsd "
        "http://www.garmin.com/xmlschemas/TrackPointExtension/v1 "
        'http://www.garmin.com/xmlschemas/TrackPointExtensionv1.xsd">\n',
    ]
    if activity.start:
        out.append(f"<metadata><time>{iso(activity.start)}</time></metadata>\n")
    out.append(f"<trk><name>{escape(activity.name)}</name><type>{escape(activity.sport)}</type>\n")
    for segment in segments:
        out.append("<trkseg>\n")
        for p in segment:
            out.append(f'<trkpt lat="{num(p.latitude)}" lon="{num(p.longitude)}">')
            if p.altitude_m is not None:
                out.append(f"<ele>{num(p.altitude_m)}</ele>")
            if p.time:
                out.append(f"<time>{iso(p.time)}</time>")
            ext = ""
            if p.temperature_c is not None:
                ext += f"<gpxtpx:atemp>{num(p.temperature_c)}</gpxtpx:atemp>"
            if p.heart_rate_bpm is not None:
                ext += f"<gpxtpx:hr>{whole(p.heart_rate_bpm)}</gpxtpx:hr>"
            if p.cadence_rpm is not None:
                ext += f"<gpxtpx:cad>{whole(p.cadence_rpm)}</gpxtpx:cad>"
            if ext:
                out.append(
                    f"<extensions><gpxtpx:TrackPointExtension>{ext}"
                    "</gpxtpx:TrackPointExtension></extensions>"
                )
            out.append("</trkpt>\n")
        out.append("</trkseg>\n")
    out.append("</trk>\n</gpx>\n")
    return "".join(out).encode()


_TCX_SPORT = {"running": "Running", "cycling": "Biking", "e_cycling": "Biking"}


def _lap_buckets(activity: Activity, samples: list[Sample]):
    """Assign timed samples to laps by lap start; one lap when laps are unusable."""
    laps = [lap for lap in activity.laps]
    if not laps or any(lap.start is None for lap in laps):
        return [(None, samples)]
    order = sorted(range(len(laps)), key=lambda i: laps[i].start)
    ordered = [laps[i] for i in order]
    starts = [lap.start for lap in ordered]
    buckets: list[list[Sample]] = [[] for _ in ordered]
    for s in samples:
        buckets[max(bisect_right(starts, s.time) - 1, 0)].append(s)
    return list(zip(ordered, buckets, strict=True))


def to_tcx(activity: Activity) -> bytes:
    samples = [s for s in activity.samples if s.time is not None]
    start = activity.start or (samples[0].time if samples else None)
    if start is None:
        raise ExportUnavailable("This activity has no timestamps, so TCX export is unavailable")
    sport = _TCX_SPORT.get(activity.sport, "Other")
    out = [
        _XML_DECL,
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2" '
        'xmlns:ns3="http://www.garmin.com/xmlschemas/ActivityExtension/v2" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:schemaLocation="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2 '
        'http://www.garmin.com/xmlschemas/TrainingCenterDatabasev2.xsd">\n',
        f"<Activities><Activity Sport={quoteattr(sport)}><Id>{iso(start)}</Id>\n",
    ]
    for lap, lap_samples in _lap_buckets(activity, samples):
        lap_start = lap.start if lap is not None else start
        timed = [s.time for s in lap_samples]
        total = None
        distance = None
        if lap is not None:
            total = lap.timer_s if lap.timer_s is not None else lap.elapsed_s
            distance = lap.distance_m
        if total is None:
            if lap is not None and lap.end is not None:
                total = (lap.end - lap_start).total_seconds()
            elif timed:
                total = (timed[-1] - lap_start).total_seconds()
        if distance is None:
            known = [s.distance_m for s in lap_samples if s.distance_m is not None]
            distance = known[-1] - known[0] if known else None
        out.append(f"<Lap StartTime={quoteattr(iso(lap_start))}>")
        out.append(f"<TotalTimeSeconds>{num(max(total or 0, 0))}</TotalTimeSeconds>")
        out.append(f"<DistanceMeters>{num(distance or 0)}</DistanceMeters>")
        out.append("<Calories>0</Calories><Intensity>Active</Intensity>")
        out.append("<TriggerMethod>Manual</TriggerMethod>\n")
        track: list[str] = []
        current_part = None
        for s in lap_samples:
            if track and s.part != current_part:
                out.append("<Track>" + "".join(track) + "</Track>\n")
                track = []
            current_part = s.part
            point = [f"<Time>{iso(s.time)}</Time>"]
            if has_position(s):
                point.append(
                    f"<Position><LatitudeDegrees>{num(s.latitude)}</LatitudeDegrees>"
                    f"<LongitudeDegrees>{num(s.longitude)}</LongitudeDegrees></Position>"
                )
            if s.altitude_m is not None:
                point.append(f"<AltitudeMeters>{num(s.altitude_m)}</AltitudeMeters>")
            if s.distance_m is not None:
                point.append(f"<DistanceMeters>{num(s.distance_m)}</DistanceMeters>")
            if s.heart_rate_bpm is not None:
                point.append(
                    f"<HeartRateBpm><Value>{whole(s.heart_rate_bpm)}</Value></HeartRateBpm>"
                )
            if s.cadence_rpm is not None:
                point.append(f"<Cadence>{whole(s.cadence_rpm)}</Cadence>")
            tpx = ""
            if s.speed_mps is not None:
                tpx += f"<ns3:Speed>{num(s.speed_mps)}</ns3:Speed>"
            if s.power_w is not None:
                tpx += f"<ns3:Watts>{whole(s.power_w)}</ns3:Watts>"
            if tpx:
                point.append(f"<Extensions><ns3:TPX>{tpx}</ns3:TPX></Extensions>")
            track.append("<Trackpoint>" + "".join(point) + "</Trackpoint>")
        if track:
            out.append("<Track>" + "".join(track) + "</Track>\n")
        out.append("</Lap>\n")
    out.append("</Activity></Activities></TrainingCenterDatabase>\n")
    return "".join(out).encode()


def to_kml(activity: Activity) -> bytes:
    segments = require_positions(activity, "KML")

    def coords(segment: list[Sample]) -> str:
        return " ".join(
            f"{num(p.longitude)},{num(p.latitude)}"
            + (f",{num(p.altitude_m)}" if p.altitude_m is not None else "")
            for p in segment
        )

    absolute = any(p.altitude_m is not None for seg in segments for p in seg)
    mode = "absolute" if absolute else "clampToGround"
    lines = "".join(
        f"<LineString><tessellate>1</tessellate><altitudeMode>{mode}</altitudeMode>"
        f"<coordinates>{coords(seg)}</coordinates></LineString>"
        for seg in segments
    )
    geometry = lines if len(segments) == 1 else f"<MultiGeometry>{lines}</MultiGeometry>"
    return (
        _XML_DECL
        + '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        + f"<name>{escape(activity.name)}</name>"
        + '<Style id="track"><LineStyle><color>ff0000ff</color><width>3</width></LineStyle></Style>'
        + f"<Placemark><name>{escape(activity.name)}</name><styleUrl>#track</styleUrl>"
        + geometry
        + "</Placemark></Document></kml>\n"
    ).encode()


def to_geojson(activity: Activity) -> bytes:
    segments = require_positions(activity, "GeoJSON")

    def point(p: Sample) -> list[float]:
        return [p.longitude, p.latitude] + ([p.altitude_m] if p.altitude_m is not None else [])

    def stamp(p: Sample) -> str | None:
        return iso(p.time) if p.time else None

    properties: dict = {
        "name": activity.name,
        "sport": activity.sport,
        "start": iso(activity.start) if activity.start else None,
    }
    if len(segments) == 1:
        geometry = {"type": "LineString", "coordinates": [point(p) for p in segments[0]]}
        times: list = [stamp(p) for p in segments[0]]
    else:
        geometry = {
            "type": "MultiLineString",
            "coordinates": [[point(p) for p in seg] for seg in segments],
        }
        times = [[stamp(p) for p in seg] for seg in segments]
    if any(p.time for seg in segments for p in seg):
        properties["coordinateProperties"] = {"times": times}
    document = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": properties, "geometry": geometry}],
    }
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()


CSV_COLUMNS = [
    "time",
    "elapsed_s",
    "lat",
    "lon",
    "altitude_m",
    "distance_m",
    "heart_rate_bpm",
    "cadence",
    "power_w",
]


def to_csv(activity: Activity) -> bytes:
    first = next((s.time for s in activity.samples if s.time), None)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)

    def cell(value) -> str:
        return "" if value is None else num(value)

    for s in activity.samples:
        elapsed = round((s.time - first).total_seconds(), 3) if s.time and first else None
        writer.writerow(
            [
                iso(s.time) if s.time else "",
                cell(elapsed),
                cell(s.latitude),
                cell(s.longitude),
                cell(s.altitude_m),
                cell(s.distance_m),
                cell(s.heart_rate_bpm),
                cell(s.cadence_rpm),
                cell(s.power_w),
            ]
        )
    return buffer.getvalue().encode()


ENCODERS: dict[str, Callable[[Activity], bytes]] = {
    "gpx": to_gpx,
    "tcx": to_tcx,
    "kml": to_kml,
    "geojson": to_geojson,
    "csv": to_csv,
}


def export_activity(activity: Activity, fmt: str) -> bytes:
    return ENCODERS[fmt](activity)


def safe_filename(name: str, start: str | datetime | None, extension: str) -> str:
    """ASCII-only '<name>-<YYYY-MM-DD>.<ext>' that is safe in a header and on disk."""
    ascii_name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-")[:60].strip("-") or "activity"
    day = start.astimezone(UTC).date().isoformat() if isinstance(start, datetime) else None
    if isinstance(start, str) and re.match(r"\d{4}-\d{2}-\d{2}", start):
        day = start[:10]
    return f"{stem}-{day or 'undated'}.{extension}"


def content_disposition(name: str, start: str | datetime | None, extension: str) -> str:
    """attachment header with an ASCII filename and an RFC 5987 filename* for unicode names."""
    ascii_file = safe_filename(name, start, extension)
    value = f'attachment; filename="{ascii_file}"'
    cleaned = "".join(ch for ch in (name or "") if ch.isprintable() and ch not in '/\\:*?"<>|')
    cleaned = cleaned.strip().strip(".")[:100]
    if cleaned and not cleaned.isascii():
        day_ext = re.search(r"-(\d{4}-\d{2}-\d{2}|undated)\.[a-z]+$", ascii_file).group(0)
        value += f"; filename*=UTF-8''{quote(cleaned + day_ext, safe='')}"
    return value
