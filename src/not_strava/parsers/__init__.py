"""File decoders. An invalid file fails visibly instead of yielding empty statistics."""

from pathlib import Path

from not_strava.models import Activity

PARSER_VERSION = "1.0.0"


class ParseError(ValueError):
    pass


def parse(data: bytes, filename: str, max_samples: int = 500_000) -> list[Activity]:
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".fit":
            from .fit import decode
        elif suffix in {".gpx", ".tcx"}:
            from .xml import decode
        else:
            raise ParseError("Supported formats: FIT, GPX, TCX (uncompressed files)")
        activities = decode(data, suffix)
        if not activities:
            raise ParseError("No activities or tracks found")
        if sum(len(a.samples) for a in activities) > max_samples:
            raise ParseError("Recording exceeds the configured sample limit")
        for index, activity in enumerate(activities):
            activity.session_index = index
            timed = [p.time for p in activity.samples if p.time is not None]
            activity.start = activity.start or (timed[0] if timed else None)
            activity.end = activity.end or (timed[-1] if timed else None)
            if any(b <= a for a, b in zip(timed, timed[1:], strict=False)):
                activity.warnings.append("non_monotonic_timestamps")
            if not timed:
                activity.warnings.append("geometry_only")
        return activities
    except ParseError:
        raise
    except Exception as exc:
        # Never include raw XML, coordinates, or vendor exception bodies in jobs/logs.
        raise ParseError(
            f"Invalid {suffix.lstrip('.').upper()} recording ({type(exc).__name__})"
        ) from exc
