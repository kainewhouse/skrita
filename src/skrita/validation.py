"""Compare Skrita's results with Garmin's own activity summaries.

Garmin's numbers are a reference, not ground truth: they can include server-side
corrections (for example elevation). The report shows where and how much the
two differ so differences can be explained, not hidden.
"""

import json
from statistics import median

# (label, Garmin summary field, Skrita metric, absolute tolerance, relative tolerance)
COMPARISONS = (
    ("distance_m", "distance", "distance_m", 1.0, 0.01),
    ("elapsed_s", "elapsedDuration", "elapsed_s", 2.0, 0.0),
    ("timer_s", "duration", "timer_s", 2.0, 0.0),
    ("moving_time_s", "movingDuration", "moving_time_s", 5.0, 0.05),
    ("filtered_gain_m", "elevationGain", "elevation_gain_m", 5.0, 0.10),
    ("filtered_loss_m", "elevationLoss", "elevation_loss_m", 5.0, 0.10),
    ("ascent_m", "elevationGain", "device_ascent_m", 1.0, 0.05),
    ("average_heart_rate_bpm", "averageHR", "average_heart_rate_bpm", 1.0, 0.0),
)


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))]


def compare_garmin(library, account: str = "personal", worst: int = 5) -> dict:
    with library.db.connect() as c:
        rows = c.execute(
            """SELECT p.external_id, p.summary_json, a.analysis_json, a.sport
            FROM provider_summaries p
            JOIN sources s ON s.provider=p.provider AND s.account=p.account
                AND s.external_id=p.external_id
            JOIN activities a ON a.import_hash=s.import_hash AND a.deleted_at IS NULL
            WHERE p.provider='garmin' AND p.account=? AND a.analysis_json IS NOT NULL
            AND (SELECT count(*) FROM activities b WHERE b.import_hash=s.import_hash) = 1""",
            (account,),
        ).fetchall()
    report = {"activities_compared": len(rows), "metrics": {}}
    for label, garmin_field, metric, abs_tol, rel_tol in COMPARISONS:
        pairs = []
        for row in rows:
            summary = json.loads(row["summary_json"])
            ours = json.loads(row["analysis_json"])["metrics"].get(metric, {}).get("value")
            theirs = summary.get(garmin_field)
            if isinstance(ours, (int, float)) and isinstance(theirs, (int, float)):
                pairs.append((row["external_id"], row["sport"], float(theirs), float(ours)))
        if not pairs:
            report["metrics"][label] = {"compared": 0}
            continue
        diffs = [ours - theirs for _, _, theirs, ours in pairs]
        abs_diffs = [abs(d) for d in diffs]
        within = sum(
            1
            for (_, _, theirs, ours) in pairs
            if abs(ours - theirs) <= max(abs_tol, rel_tol * abs(theirs))
        )
        ranked = sorted(pairs, key=lambda p: -abs(p[3] - p[2]))[:worst]
        report["metrics"][label] = {
            "compared": len(pairs),
            "within_tolerance": round(within / len(pairs), 4),
            "tolerance": f"max({abs_tol}, {rel_tol:.0%} of Garmin)",
            "median_difference": round(median(diffs), 3),
            "median_abs_difference": round(median(abs_diffs), 3),
            "p95_abs_difference": round(_percentile(abs_diffs, 0.95), 3),
            "largest": [
                {
                    "garmin_activity": external_id,
                    "sport": sport,
                    "garmin": round(theirs, 2),
                    "skrita": round(ours, 2),
                }
                for external_id, sport, theirs, ours in ranked
            ],
        }
    return report
