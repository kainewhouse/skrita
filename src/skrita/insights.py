"""Plain-language training and recovery guidance from stored results (insights 1.1.0).

Pure calculations over daily loads and overnight readings, plus one read-only
service. Definitions, thresholds and their evidence are in docs/ALGORITHMS.md
("Insights"). Nothing here writes, contacts Garmin or changes a stored result.
"""

import math
import zlib
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from statistics import mean, pstdev, stdev
from typing import TYPE_CHECKING

from skrita.garmin_archive import unpack, window_start
from skrita.home import HomeService, Row, percentile, week_start
from skrita.session_log import Entry, SessionLog

if TYPE_CHECKING:
    from skrita.library import Library

INSIGHTS_VERSION = "1.1.0"
BASELINE_DAYS = 60
BASELINE_MINIMUM = 14
RECENT_NIGHTS = 7
RECENT_MINIMUM = 3
RANGE_SD = 0.5  # half a standard deviation: the usual "smallest worthwhile change"
UNUSUAL_SD = 1.0
MODEL_DAYS = 365
MODEL_MINIMUM = 60
PATTERN_DAYS = 3 * 365
PATTERN_MINIMUM = 20
PATTERN_T = 3.0
BLOCK_DAYS = 28
PLANNED_DAYS = 7
USUAL_DAYS = 84
BIG_DAY_PERCENTILE = 0.8
RUN_WINDOW_DAYS = 30
RUN_STEP = 1.10
RUNNING = {"running", "indoor_running"}
STRENGTH = {"training", "strength_training"}
SLEEP_TARGET_H = 7.0
BEDTIME_SPREAD_MIN = 60
HARD_MINUTES_LOW = 20
HARD_SHARE_HIGH = 0.2
LOAD_DROP, LOAD_RISE = 0.75, 1.3

SOURCES = {
    "hrv": (
        "HRV-guided training, systematic review (2021)",
        "https://pubmed.ncbi.nlm.nih.gov/34489178/",
    ),
    "run_spike": (
        "Single-session distance and injury, 5,205 runners (2025)",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC12421110",
    ),
    "fitness": (
        "Cardiorespiratory fitness and mortality, overview (2024)",
        "https://pubmed.ncbi.nlm.nih.gov/38599681/",
    ),
    "strength": (
        "Muscle-strengthening activity and mortality (2022)",
        "https://pubmed.ncbi.nlm.nih.gov/35228201/",
    ),
    "regularity": (
        "Sleep regularity and mortality, UK Biobank (2023)",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10782501/",
    ),
    "sleep": (
        "Recommended sleep for adults, AASM/SRS consensus (2015)",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC4434546/",
    ),
}


@dataclass(slots=True)
class Night:
    """One Garmin calendar day whose sleep the watch recorded."""

    sleep_s: float | None = None
    bed_min: float | None = None  # minutes after 18:00, local
    hrv: float | None = None
    rhr: float | None = None


@dataclass
class Inputs:
    nights: dict[date, Night] = field(default_factory=dict)
    vo2: dict[date, float] = field(default_factory=dict)
    rows: list[Row] = field(default_factory=list)
    log: list[Entry] = field(default_factory=list)  # may include planned days
    about: str = ""


def days_before(day: date, first: int, last: int):
    """Dates ``first`` … ``last`` days before ``day``."""
    return [day - timedelta(days=n) for n in range(first, last + 1)]


def sentence_number(value: float) -> str:
    return f"{value:,.0f}"


class Series:
    """A nightly measurement with a trailing personal baseline."""

    def __init__(self, nights: dict[date, Night], name: str, log: bool):
        self.log = log
        self.raw = {d: v for d, n in nights.items() if (v := getattr(n, name)) is not None}
        self.values = {d: math.log(v) if log else v for d, v in self.raw.items()}

    def window(self, day: date, first: int, last: int) -> list[float]:
        return [self.values[d] for d in days_before(day, first, last) if d in self.values]

    def baseline(self, day: date, skip: int = 0) -> tuple[float, float] | None:
        """Mean and SD of the 60 days before ``day`` (after skipping the newest ``skip``)."""
        sample = self.window(day, 1 + skip, BASELINE_DAYS + skip)
        if len(sample) < BASELINE_MINIMUM:
            return None
        spread = stdev(sample)
        return (mean(sample), spread) if spread > 0 else None

    def deviation(self, day: date) -> float | None:
        """Percent from baseline when logged, else in the measurement's own unit."""
        base = self.baseline(day)
        if base is None or day not in self.values:
            return None
        change = self.values[day] - base[0]
        return 100 * (math.exp(change) - 1) if self.log else change

    def show(self, value: float) -> float:
        return math.exp(value) if self.log else value


def least_squares(x: list[tuple[float, ...]], y: list[float]) -> list[float] | None:
    """Ordinary least squares with an intercept, by Gaussian elimination."""
    rows = [(1.0, *r) for r in x]
    size = len(rows[0])
    matrix = [
        [sum(r[i] * r[j] for r in rows) for j in range(size)]
        + [sum(r[i] * v for r, v in zip(rows, y, strict=True))]
        for i in range(size)
    ]
    for i in range(size):
        pivot = max(range(i, size), key=lambda k: abs(matrix[k][i]))
        if abs(matrix[pivot][i]) < 1e-9:
            return None
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        for k in range(size):
            if k != i:
                factor = matrix[k][i] / matrix[i][i]
                matrix[k] = [a - factor * b for a, b in zip(matrix[k], matrix[i], strict=True)]
    return [matrix[i][size] / matrix[i][i] for i in range(size)]


def load_response(series: Series, loads: dict[date, float], day: date) -> dict | None:
    """What this person's reading normally does after the last two days' load.

    Fitted on the year before ``day`` only, so a morning never explains itself.
    """
    x, y = [], []
    for d in days_before(day, 1, MODEL_DAYS):
        base = series.baseline(d)
        if base is not None and d in series.values:
            x.append(tuple(loads.get(d - timedelta(days=n), 0.0) for n in (1, 2)))
            y.append(series.values[d] - base[0])
    if len(y) < MODEL_MINIMUM:
        return None
    fit = least_squares(x, y)
    if fit is None:
        return None

    def predict(r):
        return fit[0] + fit[1] * r[0] + fit[2] * r[1]

    spread = math.sqrt(sum((v - predict(r)) ** 2 for r, v in zip(x, y, strict=True)) / (len(y) - 3))
    if spread <= 0:
        return None
    recent = tuple(loads.get(day - timedelta(days=n), 0.0) for n in (1, 2))
    return {"expected": predict(recent), "spread": spread, "nights": len(y)}


def reading(series: Series, loads: dict[date, float], day: date) -> dict:
    """Last night, the recent average and the normal range for one measurement."""
    result = {
        "last": series.raw.get(day),
        "average": None,
        "average_nights": 0,
        "normal_low": None,
        "normal_high": None,
        "position": None,
        "expected": None,
        "unexpected_sd": None,
        "typical": None,
    }
    recent = series.window(day, 0, RECENT_NIGHTS - 1)
    result["average_nights"] = len(recent)
    base = series.baseline(day, skip=RECENT_NIGHTS - 1)
    if base is not None:
        low, high = base[0] - RANGE_SD * base[1], base[0] + RANGE_SD * base[1]
        result |= {"normal_low": series.show(low), "normal_high": series.show(high)}
        if len(recent) >= RECENT_MINIMUM:
            now = mean(recent)
            result["average"] = series.show(now)
            result["position"] = "below" if now < low else "above" if now > high else "within"
    night_base = series.baseline(day)
    if night_base is not None:
        result["typical"] = series.show(night_base[0])
        model = load_response(series, loads, day)
        if model is not None:
            result["expected"] = series.show(night_base[0] + model["expected"])
            if day in series.values:
                gap = series.values[day] - night_base[0] - model["expected"]
                result["unexpected_sd"] = gap / model["spread"]
    return result


def today_card(
    hrv: dict,
    rhr: dict,
    night: Night | None,
    yesterday: float,
    big_day: float | None,
    trained_today: bool = False,
):
    """One of recover, easy, steady, ready or unknown, with the reasons in words."""
    reasons = []
    hrv_gap, rhr_gap = hrv["unexpected_sd"], rhr["unexpected_sd"]
    hrv_odd = hrv_gap is not None and hrv_gap <= -UNUSUAL_SD
    rhr_odd = rhr_gap is not None and rhr_gap >= UNUSUAL_SD
    trend_low = hrv["position"] == "below"
    trend_high = rhr["position"] == "above"
    big = big_day is not None and yesterday >= big_day
    short = night is not None and night.sleep_s is not None and night.sleep_s < 5 * 3600

    if hrv["position"] is None and hrv["last"] is None and rhr["last"] is None:
        text = "The watch recorded no usable sleep recently, so there is no recovery reading."
        if big:
            text += " Yesterday was one of your bigger days."
        return {"state": "unknown", "title": "No recovery reading", "reasons": [text]}

    if hrv["last"] is not None and hrv["typical"] is not None:
        line = f"Overnight HRV {hrv['last']:.0f} ms, typical {hrv['typical']:.0f}."
        if hrv_gap is not None and hrv["expected"] is not None:
            if hrv_odd:
                line += f" Lower than the {hrv['expected']:.0f} your recent training explains."
            elif hrv["last"] < 0.9 * hrv["typical"]:
                line += " A normal dip for you after that training."
        reasons.append(line)
    elif hrv["last"] is None:
        reasons.append("No HRV reading last night, so this uses your recent average.")
    if hrv["position"] is not None:
        where = {"below": "below", "within": "inside", "above": "above"}[hrv["position"]]
        reasons.append(
            f"{hrv['average_nights']}-night HRV average {hrv['average']:.0f} ms, {where} your "
            f"normal range of {hrv['normal_low']:.0f}–{hrv['normal_high']:.0f}."
        )
    if rhr["last"] is not None and rhr["typical"] is not None and (rhr_odd or trend_high):
        reasons.append(f"Resting heart rate {rhr['last']:.0f} bpm, typical {rhr['typical']:.0f}.")
    if big:
        reasons.append(f"Yesterday's load of {sentence_number(yesterday)} was a big day for you.")
    if short:
        reasons.append(f"You slept {night.sleep_s / 3600:.1f} hours.")

    # Two half-SD trends alone are common in a hard block, so one night must also stand out.
    if (hrv_odd and rhr_odd) or (trend_low and trend_high and (hrv_odd or rhr_odd)):
        state, title = "recover", "Take it easy today"
        reasons.append(
            "HRV and resting heart rate both point the same way. Poor sleep, stress, alcohol, "
            "travel or an oncoming illness can do this."
        )
    elif trend_low or hrv_odd or big or short:
        state, title = "easy", "Keep it easy today"
    elif hrv["position"] in {"within", "above"} and hrv["last"] is not None and not trend_high:
        state, title = "ready", "Good day for something hard"
    else:
        state, title = "steady", "Train as planned"
    if trained_today and state in {"ready", "steady"}:
        state, title = "steady", "Today's training is recorded"
    return {"state": state, "title": title, "reasons": reasons}


def welch(a: list[float], b: list[float]) -> tuple[float, float]:
    error = math.sqrt(stdev(a) ** 2 / len(a) + stdev(b) ** 2 / len(b))
    difference = mean(a) - mean(b)
    return difference, difference / error if error > 0 else 0.0


def compare(id_: str, title: str, unit: str, cases, controls) -> dict:
    """Mean difference between two sets of nights, reported only when it is stable.

    ``cases``/``controls`` are (day, value). A pattern is clear when each group has
    20 nights, |t| >= 3, and both chronological halves agree on the direction.
    """
    result = {
        "id": id_,
        "title": title,
        "unit": unit,
        "difference": None,
        "cases": len(cases),
        "controls": len(controls),
        "clear": False,
    }
    if min(len(cases), len(controls)) < PATTERN_MINIMUM:
        return result | {"state": "not_enough_nights"}
    difference, t = welch([v for _, v in cases], [v for _, v in controls])
    middle = sorted(d for d, _ in cases)[len(cases) // 2]
    signs = []
    for early in (True, False):
        a = [v for d, v in cases if (d < middle) == early]
        b = [v for d, v in controls if (d < middle) == early]
        signs.append(mean(a) - mean(b) if a and b else 0.0)
    clear = abs(t) >= PATTERN_T and all(s * difference > 0 for s in signs)
    return result | {
        "difference": difference,
        "clear": clear,
        "state": "clear" if clear else "no_clear_pattern",
    }


def patterns(inputs: Inputs, loads: dict[date, float], hrv: Series, rhr: Series, day: date):
    """Personal associations over three years. Associations, not causes."""
    window = days_before(day, 0, PATTERN_DAYS - 1)
    active = [loads[d] for d in window if loads.get(d, 0) > 0]
    if len(active) < PATTERN_MINIMUM:
        return None, []
    big, middling = percentile(active, BIG_DAY_PERCENTILE), percentile(active, 0.5)
    found = []
    for name, series, unit in (("HRV", hrv, "%"), ("Resting heart rate", rhr, "bpm")):
        values = {d: v for d in window if (v := series.deviation(d)) is not None}
        before = {d: loads.get(d - timedelta(days=1), 0.0) for d in values}
        quiet = {d: v for d, v in values.items() if before[d] < middling}
        key = "hrv" if series is hrv else "rhr"
        found.append(
            compare(
                f"big_day_{key}",
                f"{name} the night after a big day, against rest days",
                unit,
                [(d, v) for d, v in values.items() if before[d] >= big],
                [(d, v) for d, v in values.items() if before[d] == 0],
            )
        )
        slept = {d: inputs.nights[d].sleep_s / 3600 for d in quiet if inputs.nights[d].sleep_s}
        found.append(
            compare(
                f"short_sleep_{key}",
                f"{name} after under 6 hours of sleep, against 7 or more",
                unit,
                [(d, quiet[d]) for d, h in slept.items() if h < 6],
                [(d, quiet[d]) for d, h in slept.items() if h >= 7],
            )
        )
        beds = {d: b for d in quiet if (b := inputs.nights[d].bed_min) is not None}
        if len(beds) >= 2 * PATTERN_MINIMUM:
            late, early = (
                percentile(list(beds.values()), 0.75),
                percentile(list(beds.values()), 0.5),
            )
            late = 15 * round(late / 15)  # a cut-off people recognise
            clock = datetime(2000, 1, 1, 18) + timedelta(minutes=late)
            found.append(
                compare(
                    f"late_night_{key}",
                    f"{name} when asleep after {clock:%H:%M}, against your earlier half of nights",
                    unit,
                    [(d, quiet[d]) for d, b in beds.items() if b >= late],
                    [(d, quiet[d]) for d, b in beds.items() if b <= early],
                )
            )
    return big, found


def rebound(loads: dict[date, float], hrv: Series, day: date, big: float) -> list[dict]:
    """HRV on the mornings after a big day when only light days followed it."""
    result = []
    light = big / 3
    for after in (1, 2, 3):
        values = []
        for d in days_before(day, after, PATTERN_DAYS):
            between = (loads.get(d + timedelta(days=n), 0.0) for n in range(1, after))
            if loads.get(d, 0.0) >= big and all(v < light for v in between):
                change = hrv.deviation(d + timedelta(days=after))
                if change is not None:
                    values.append(change)
        result.append(
            {
                "days_after": after,
                "nights": len(values),
                "change_pct": mean(values) if len(values) >= 10 else None,
            }
        )
    return result


def summary(inputs: Inputs, first: date, last: date) -> dict[str, float | None]:
    """Weekly training averages and nightly means between two inclusive dates."""
    weeks = ((last - first).days + 1) / 7
    rows = [r for r in inputs.rows if r.day and first <= r.day <= last]
    nights = [n for d, n in inputs.nights.items() if first <= d <= last]
    zones = [
        sum(column)
        for column in zip(*(r.zone_seconds for r in rows if r.zone_seconds), strict=True)
    ]
    minimum = max(3, round(0.15 * ((last - first).days + 1)))

    def average(name, scale=1.0, reduce=mean):
        values = [v for n in nights if (v := getattr(n, name)) is not None]
        return reduce(values) / scale if len(values) >= minimum else None

    fitness = [v for d, v in inputs.vo2.items() if first <= d <= last]
    return {
        "load": sum(r.load or 0 for r in rows) / weeks,
        "hours": sum(r.moving_time_s or 0 for r in rows) / 3600 / weeks,
        "climb_m": sum(r.elevation_gain_m or 0 for r in rows) / weeks,
        "hard_min": sum(zones[3:]) / 60 / weeks if zones else 0.0,
        "hrv": average("hrv", reduce=lambda v: math.exp(mean(math.log(x) for x in v))),
        "resting_hr": average("rhr"),
        "sleep_h": average("sleep_s", 3600),
        "bedtime_spread_min": average("bed_min", reduce=pstdev),
        "vo2max": mean(fitness) if len(fitness) >= 3 else None,
    }


# id, title, unit, better direction (0 = depends on the goal), smallest change worth a colour
BLOCK = (
    ("load", "Training load a week", "", 0, 0),
    ("hours", "Moving time a week", "h", 0, 0),
    ("climb_m", "Climbing a week", "m", 0, 0),
    ("hard_min", "Hard minutes a week", "min", 0, 0),
    ("hrv", "Overnight HRV", "ms", 1, 3),
    ("resting_hr", "Resting heart rate", "bpm", -1, 1.5),
    ("sleep_h", "Sleep a night", "h", 1, 0.25),
    ("bedtime_spread_min", "Bedtime spread", "min", -1, 15),
    ("vo2max", "Running VO₂ max (Garmin)", "", 1, 0.7),
)


def block(inputs: Inputs, day: date) -> dict:
    """The last four weeks against the twelve before, and the same weeks last year."""
    start = day - timedelta(days=BLOCK_DAYS - 1)
    now = summary(inputs, start, day)
    usual = summary(inputs, start - timedelta(days=USUAL_DAYS), start - timedelta(days=1))
    old = summary(inputs, start - timedelta(days=364), day - timedelta(days=364))
    # A comparison needs its whole window inside the history of that kind of data.
    training = min((r.day for r in inputs.rows if r.day), default=day)
    overnight = min(inputs.nights, default=day)
    for window, begin in (
        (usual, start - timedelta(days=USUAL_DAYS)),
        (old, start - timedelta(days=364)),
    ):
        for id_, _, _, better, _ in BLOCK:
            if (overnight if better and id_ != "vo2max" else training) > begin:
                window[id_] = None
    measures = []
    for id_, title, unit, better, step in BLOCK:
        trend = None
        if better and now[id_] is not None and usual[id_] is not None:
            change = (now[id_] - usual[id_]) * better
            trend = "better" if change >= step else "worse" if change <= -step else "steady"
        measures.append(
            {
                "id": id_,
                "title": title,
                "unit": unit,
                "current": now[id_],
                "usual": usual[id_],
                "last_year": old[id_],
                "trend": trend,
            }
        )
    return {
        "start": start.isoformat(),
        "end": day.isoformat(),
        "usual_weeks": USUAL_DAYS // 7,
        "nights": sum(start <= d <= day for d in inputs.nights),
        "measures": measures,
    }


def intensity(rows: list[Row], day: date) -> dict:
    """Share of recorded heart-rate time below 70%, 70–80% and above 80% of reserve."""
    start = day - timedelta(days=BLOCK_DAYS - 1)
    easy = moderate = hard = 0.0
    for r in rows:
        if r.day and start <= r.day <= day and r.zone_seconds:
            z = r.zone_seconds
            easy += z[0] + z[1] + (r.below_zone_seconds or 0)
            moderate += z[2]
            hard += z[3] + z[4]
    total = easy + moderate + hard
    return {
        "days": BLOCK_DAYS,
        "seconds": total,
        "easy": easy / total if total else None,
        "moderate": moderate / total if total else None,
        "hard": hard / total if total else None,
    }


def week_plan(rows: list[Row], loads: dict[date, float], day: date, strained: bool) -> dict:
    """A load range for the current week and a cap for the longest run."""
    monday = week_start(day)
    totals = [
        sum(loads.get(monday - timedelta(days=7 * k - n), 0.0) for n in range(7))
        for k in range(1, 17)
    ]
    first = min((r.day for r in rows if r.day), default=day)
    so_far = sum(loads.get(monday + timedelta(days=n), 0.0) for n in range((day - monday).days + 1))
    plan = {
        "start": monday.isoformat(),
        "so_far": so_far,
        "recent_week": None,
        "mode": None,
        "low": None,
        "high": None,
        "text": "Four weeks of history are needed for a weekly range.",
        "longest_run_m": None,
        "run_cap_m": None,
    }
    if first <= monday - timedelta(days=28):
        recent = mean(totals[:4])
        earlier = mean(totals[4:]) if first <= monday - timedelta(days=7 * 16) else None
        if strained:
            mode, low, high = "recover", 0.6, 0.8
            text = "Recovery is off, so a lighter week than your recent average."
        elif earlier and recent < LOAD_DROP * earlier:
            mode, low, high = "rebuild", 1.0, 1.25
            text = "You have eased off lately. Build back in steps rather than in one jump."
        elif earlier and recent > LOAD_RISE * earlier:
            mode, low, high = "hold", 0.85, 1.0
            text = "You have built up quickly. Hold here and let it settle."
        else:
            mode, low, high = "build", 0.95, 1.1
            text = "Around your recent average, or slightly more if you feel good."
        plan |= {
            "recent_week": recent,
            "mode": mode,
            "low": low * recent,
            "high": high * recent,
            "text": text,
        }
    runs = [
        r.distance_m
        for r in rows
        if r.sport in RUNNING
        and r.distance_m
        and r.day
        and day - timedelta(days=RUN_WINDOW_DAYS) <= r.day <= day
    ]
    if runs:
        plan |= {"longest_run_m": max(runs), "run_cap_m": RUN_STEP * max(runs)}
    return plan


def focus(inputs: Inputs, card: dict, four_weeks: dict, mix: dict, plan: dict, day: date):
    """At most three things worth changing, most useful first."""
    now = {m["id"]: m for m in four_weeks["measures"]}
    items = []

    def add(id_, title, detail, source=None):
        label, url = SOURCES[source] if source else (None, None)
        items.append(
            {"id": id_, "title": title, "detail": detail, "source": label, "source_url": url}
        )

    if card["state"] == "recover":
        add(
            "recover",
            "Let recovery catch up",
            "Skip intensity until HRV and resting heart rate return to normal. If you feel ill, rest.",
            "hrv",
        )
    if four_weeks["nights"] < BLOCK_DAYS / 2:
        add(
            "wear_watch",
            "Wear the watch to bed",
            f"It recorded {four_weeks['nights']} of the last {BLOCK_DAYS} nights. Recovery advice "
            "needs at least three nights a week.",
        )
    sleep = now["sleep_h"]["current"]
    if sleep is not None and sleep < SLEEP_TARGET_H:
        add(
            "sleep",
            "Sleep a little longer",
            f"You averaged {sleep:.1f} hours a night. Adults are advised to get at least 7.",
            "sleep",
        )
    current, usual = now["load"]["current"], now["load"]["usual"]
    if usual and current < LOAD_DROP * usual and card["state"] != "recover":
        add(
            "rebuild",
            "Rebuild your weekly volume",
            f"Load is down {100 * (1 - current / usual):.0f}% on the previous twelve weeks. "
            "That is fine as a planned break; otherwise fitness fades.",
        )
    elif usual and current > LOAD_RISE * usual:
        add(
            "hold",
            "Hold your volume steady",
            f"Load is up {100 * (current / usual - 1):.0f}% on the previous twelve weeks.",
        )
    if mix["hard"] is not None and mix["hard"] > HARD_SHARE_HIGH:
        add(
            "more_easy",
            "Make the easy days easier",
            f"{100 * mix['hard']:.0f}% of your time was hard. Most endurance plans stay under 20%.",
        )
    elif mix["seconds"] and now["hard_min"]["current"] < HARD_MINUTES_LOW:
        if card["state"] != "recover":
            add(
                "intensity",
                "Add one hard session a week",
                f"You averaged {now['hard_min']['current']:.0f} hard minutes a week. Aerobic "
                "fitness is strongly linked to long-term health, and intensity helps raise it.",
                "fitness",
            )
    spread = now["bedtime_spread_min"]["current"]
    if spread is not None and spread > BEDTIME_SPREAD_MIN:
        add(
            "bedtime",
            "Keep a steadier bedtime",
            f"Your bedtime varies by about {spread:.0f} minutes. Regular sleep was linked to "
            "lower mortality more strongly than sleep length.",
            "regularity",
        )
    start = day - timedelta(days=BLOCK_DAYS - 1)
    strength_days = [r.day for r in inputs.rows if r.sport in STRENGTH and r.day]
    strength_days += [e.day for e in inputs.log if e.strength]
    if inputs.rows and not any(start <= d <= day for d in strength_days):
        add(
            "strength",
            "Add some strength work",
            "No strength sessions were recorded or logged in four weeks. The lowest risk in long-term "
            "studies was at 30–60 minutes a week. If you do it without the watch, add it to your log.",
            "strength",
        )
    return items[:3]


def build(inputs: Inputs, day: date) -> dict:
    """Everything the Insights screen shows for one morning."""
    inputs.nights = {d: n for d, n in inputs.nights.items() if d <= day}
    inputs.rows = [r for r in inputs.rows if r.day is not None and r.day <= day]
    inputs.vo2 = {d: v for d, v in inputs.vo2.items() if d <= day}
    loads: dict[date, float] = {}
    for r in inputs.rows:
        loads[r.day] = loads.get(r.day, 0.0) + (r.load or 0.0)
    hrv, rhr = Series(inputs.nights, "hrv", True), Series(inputs.nights, "rhr", False)
    big, found = patterns(inputs, loads, hrv, rhr, day)
    hrv_now, rhr_now = reading(hrv, loads, day), reading(rhr, loads, day)
    yesterday = loads.get(day - timedelta(days=1), 0.0)
    card = today_card(
        hrv_now, rhr_now, inputs.nights.get(day), yesterday, big, loads.get(day, 0.0) > 0
    )
    four_weeks = block(inputs, day)
    mix = intensity(inputs.rows, day)
    strained = card["state"] == "recover" or hrv_now["position"] == "below"
    plan = week_plan(inputs.rows, loads, day, strained)
    active = sorted(v for v in loads.values() if v > 0)
    return {
        "version": INSIGHTS_VERSION,
        "as_of": day.isoformat(),
        "today": card
        | {
            "hrv": hrv_now,
            "resting_hr": rhr_now,
            "sleep_s": n.sleep_s if (n := inputs.nights.get(day)) else None,
            "yesterday_load": yesterday,
            # Where yesterday ranks among this person's own active days.
            "yesterday_percentile": bisect_right(active, yesterday) / len(active)
            if active and yesterday
            else None,
        },
        "focus": focus(inputs, card, four_weeks, mix, plan, day),
        "week": plan,
        "block": four_weeks,
        "intensity": mix,
        "patterns": {
            "days": PATTERN_DAYS,
            "big_day_load": big,
            "items": found,
            "rebound": rebound(loads, hrv, day, big) if big else [],
        },
        "unscored_activities": sum(
            r.training != "scored" and r.day > day - timedelta(days=BLOCK_DAYS) for r in inputs.rows
        ),
        "sources": [{"label": label, "url": url} for label, url in SOURCES.values()],
    }


def _number(row, path, low, high) -> float | None:
    for key in path:
        row = row.get(key) if isinstance(row, dict) else None
    if isinstance(row, bool) or not isinstance(row, (int, float)) or not math.isfinite(row):
        return None
    return float(row) if low <= row <= high else None


def read_garmin(db, last: date) -> tuple[dict[date, Night], dict[date, float]]:
    """Overnight readings and running VO2 max from the archive.

    Garmin also reports a resting heart rate for days without recorded sleep. It
    is then taken while awake and runs several beats higher, so it is not used.
    """
    first = last - timedelta(days=PATTERN_DAYS + BASELINE_DAYS)
    records: dict[str, dict[date, dict]] = {}
    names = ("daily-summaries", "sleep-summaries", "hrv-summaries", "vo2-max")
    with db.connect() as c:
        stored = c.execute(
            f"""SELECT dataset,payload FROM garmin_data WHERE status=200 AND payload IS NOT NULL
            AND dataset IN ({",".join("?" * len(names))}) AND key>=? AND key<=? ORDER BY key""",
            (*names, window_start(first).isoformat(), last.isoformat()),
        ).fetchall()
    for row in stored:
        try:
            body = unpack(row["payload"])
        except (ValueError, OSError, EOFError, zlib.error):
            continue
        name = row["dataset"]
        wrapper = {"daily-summaries": "data", "hrv-summaries": "hrvSummaries"}.get(name)
        if wrapper:
            body = body.get(wrapper) if isinstance(body, dict) else None
        for item in body if isinstance(body, list) else []:
            if name == "vo2-max":
                item = item.get("generic") if isinstance(item, dict) else None
            if not isinstance(item, dict):
                continue
            try:
                records.setdefault(name, {})[date.fromisoformat(item["calendarDate"])] = item
            except (KeyError, TypeError, ValueError):
                continue
    nights = {}
    for day, item in records.get("sleep-summaries", {}).items():
        sleep = _number(item, ("sleepTimeSeconds",), 1, 86400)
        if sleep is None or not first <= day <= last:
            continue
        begin = _number(item, ("sleepStartTimestampLocal",), 0, 1e14)
        bed = None
        if begin is not None:  # Garmin encodes local wall-clock time as if it were UTC
            clock = datetime.fromtimestamp(begin / 1000, UTC)
            bed = (clock.hour * 60 + clock.minute - 18 * 60) % 1440
        daily = records.get("daily-summaries", {}).get(day)
        nights[day] = Night(
            sleep_s=sleep,
            bed_min=bed,
            hrv=_number(records.get("hrv-summaries", {}).get(day), ("lastNightAvg",), 1, 500),
            rhr=_number(daily, ("heartRate", "restingValue"), 20, 250),
        )
    fitness = {
        day: value
        for day, item in records.get("vo2-max", {}).items()
        if (value := _number(item, ("vo2MaxPreciseValue",), 10, 100)) is not None
    }
    return nights, fitness


class InsightsService:
    def __init__(self, library: "Library"):
        self.library = library

    def read(self, timezone: str | None = None, as_of: date | None = None):
        """The timezone, day and stored inputs behind one morning."""
        name, _, day, _, rows, _ = HomeService(self.library)._read(timezone, as_of, efforts=False)
        nights, vo2 = read_garmin(self.library.db, day)
        log = SessionLog(self.library.db)
        window = day - timedelta(days=BLOCK_DAYS - 1), day + timedelta(days=PLANNED_DAYS)
        return name, day, Inputs(nights, vo2, rows, log.entries(*window), log.about())

    def insights(self, timezone: str | None = None, as_of: date | None = None) -> dict:
        name, day, inputs = self.read(timezone, as_of)
        return build(inputs, day) | {"timezone": name}
