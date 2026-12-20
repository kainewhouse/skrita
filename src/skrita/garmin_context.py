"""Read only an explicit allowlist of fields from the local Garmin activity archive."""

import json
import math
import zlib

from skrita.garmin_archive import unpack

# Keys are paired with their required effective sport. A user override always wins.
PROFILES = {
    ("running", "trail_running"): "trail_running",
    ("cycling", "mountain_biking"): "mountain_biking",
    ("cycling", "gravel_cycling"): "gravel_cycling",
    ("cycling", "road_biking"): "road_biking",
    ("alpine_skiing", "backcountry_skiing"): "backcountry_skiing",
    ("alpine_skiing", "backcountry_skiing_snowboarding"): "backcountry_skiing",
    ("alpine_skiing", "backcountry_skiing_snowboarding_ws"): "backcountry_skiing",
    ("alpine_skiing", "resort_skiing"): "resort_skiing",
    ("alpine_skiing", "resort_skiing_snowboarding_ws"): "resort_skiing",
    ("cross_country_skiing", "skate_skiing_ws"): "skate_skiing",
    ("swimming", "lap_swimming"): "lap_swimming",
    ("swimming", "open_water_swimming"): "open_water_swimming",
    ("training", "strength_training"): "strength_training",
}

FIT_PROFILES = {
    ("alpine_skiing", "backcountry"): "backcountry_skiing",
    ("running", "trail"): "trail_running",
    ("cycling", "mountain"): "mountain_biking",
}

SPLITS = {
    "running": {"RWD_RUN": "run", "RWD_WALK": "walk", "RWD_STAND": "stand"},
    "alpine_skiing": {"SKI_RUN_SPLIT": "ski", "SKI_LIFT_SPLIT": "lift"},
}
SPLITS["indoor_running"] = SPLITS["running"]
SPLITS["snowboarding"] = SPLITS["alpine_skiing"]

# destination: (detail field, summary fallback, lower and upper display bounds)
COMMON = {
    "aerobic": ("trainingEffect", "aerobicTrainingEffect", 0, 5),
    "anaerobic": ("anaerobicTrainingEffect", "anaerobicTrainingEffect", 0, 5),
    "training_load": ("activityTrainingLoad", "activityTrainingLoad", 0, 10000),
    "stamina_start": ("beginPotentialStamina", None, 0, 100),
    "stamina_end": ("endPotentialStamina", None, 0, 100),
    "battery_change": ("differenceBodyBattery", "differenceBodyBattery", -100, 100),
    "temperature_c": ("averageTemperature", None, -80, 70),
}
RUN = {
    "stride_cm": ("strideLength", "avgStrideLength", 5, 400),
    "vertical_cm": ("verticalOscillation", "avgVerticalOscillation", 0, 40),
    "vertical_ratio": ("verticalRatio", "avgVerticalRatio", 0, 100),
    "contact_ms": ("groundContactTime", "avgGroundContactTime", 1, 2000),
    "steps": ("steps", "steps", 1, 1000000),
    "cadence_spm": ("averageRunCadence", "averageRunningCadenceInStepsPerMinute", 1, 300),
}
RIDE = {
    "grit": ("grit", "grit", 0, 10000),
    "flow": ("avgFlow", "avgFlow", 0, 10000),
    "left_balance": ("leftBalance", "avgLeftBalance", 0, 100),
    "right_balance": ("rightBalance", None, 0, 100),
    "normalized_w": ("normalizedPower", "normPower", 0, 3000),
    "jumps": ("jumpCount", "jumpCount", 0, 10000),
}
SWIM = {
    "lengths": ("numberOfActiveLengths", "activeLengths", 1, 100000),
    "swolf": ("averageSWOLF", "averageSwolf", 1, 10000),
    "strokes": ("totalNumberOfStrokes", "strokes", 1, 1000000),
}
STRENGTH = {
    "reps": ("totalExerciseReps", "totalReps", 1, 100000),
    "sets": ("activeSets", "activeSets", 1, 10000),
}
EFFECTS = {
    "AEROBIC_BASE",
    "TEMPO",
    "SPEED",
    "RECOVERY",
    "LACTATE_THRESHOLD",
    "ANAEROBIC_CAPACITY",
    "VO2MAX",
}


def number(value, low, high):
    if type(value) in (int, float) and low <= value <= high and math.isfinite(value):
        return value
    return None


def summary_profile(sport, listing):
    activity_type = listing.get("activityType")
    key = activity_type.get("typeKey") if isinstance(activity_type, dict) else None
    return PROFILES.get((sport, key)) if isinstance(key, str) else None


def source_stats(sport, listing, detail):
    """Never attach a parent's totals to its individual multisport sessions."""
    summary = detail.get("summaryDTO")
    summary = summary if isinstance(summary, dict) else {}
    fields = COMMON.copy()
    if sport in {"running", "indoor_running", "trail_running"}:
        fields.update(RUN)
    if sport in {"cycling", "indoor_cycling", "e_cycling"}:
        fields.update(RIDE)
    if sport == "swimming":
        fields.update(SWIM)
    if sport == "training":
        fields.update(STRENGTH)
    values = {}
    for name, (key, fallback, low, high) in fields.items():
        value = number(summary.get(key), low, high)
        if value is None and fallback:
            value = number(listing.get(fallback), low, high)
        if value is not None:
            values[name] = value
    effect = summary.get("trainingEffectLabel") or listing.get("trainingEffectLabel")
    effect = effect if isinstance(effect, str) and effect in EFFECTS else None
    phases = []
    split_names = SPLITS.get(sport, {})
    splits = detail.get("splitSummaries") or listing.get("splitSummaries")
    for row in splits if isinstance(splits, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("splitType"), str):
            continue
        name = split_names.get(row["splitType"])
        duration = number(row.get("duration"), 0, 10**7)
        if name and duration and not any(p["kind"] == name for p in phases):
            phases.append(
                dict(
                    kind=name,
                    duration_s=duration,
                    distance_m=number(row.get("distance"), 0, 10**7),
                    count=number(row.get("noOfSplits"), 1, 100000),
                )
            )
    if not values and not phases and not effect:
        return None
    return dict(values=values, effect=effect, phases=phases, has_detail=bool(summary))


def activity_source(db, row, activity):
    sport = row["sport"]
    fallback = FIT_PROFILES.get((sport, activity.sub_sport)) if not row["sport_override"] else None
    with db.connect() as c:
        source = c.execute(
            """SELECT p.summary_json,g.payload FROM sources s
            JOIN provider_summaries p USING(provider,account,external_id)
            LEFT JOIN garmin_data g ON g.dataset='activity' AND g.key=s.external_id AND g.status=200
            WHERE s.provider='garmin' AND s.import_hash=?
            AND NOT EXISTS(SELECT 1 FROM activities a WHERE a.import_hash=s.import_hash AND a.id!=?)
            ORDER BY p.fetched_at DESC,s.external_id LIMIT 1""",
            (row["import_hash"], row["id"]),
        ).fetchone()
    if not source:
        return fallback, None
    try:
        listing = json.loads(source["summary_json"])
        if not isinstance(listing, dict):
            return fallback, None
    except ValueError:
        return fallback, None
    try:
        detail = unpack(source["payload"])
    except (ValueError, OSError, EOFError, zlib.error):
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    if listing.get("isParent") or detail.get("isMultiSportParent"):
        return fallback, None
    display = summary_profile(sport, listing)
    return display or (fallback if not listing.get("activityType") else None), source_stats(
        sport, listing, detail
    )
