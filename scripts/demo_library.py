"""The fictional library behind the iPhone demo: invented routes, outings and device data.

Everything is computed from the tables below. No recording, map trace or device export is
read, so the result depends only on this file. The routes are smooth curves drawn on an
arbitrary patch of open country; they follow no real trail.
"""

import json
from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from math import cos, exp, hypot, pi, radians, sin

from garmin_fit_sdk import Encoder, Profile

from skrita.discovery import REPORT_FILE, scan
from skrita.garmin_archive import BY_NAME, GarminArchive, window_start
from skrita.library import Library
from skrita.metadata import MetadataPatch
from skrita.power import FtpProfile
from skrita.storage import atomic_write
from skrita.training import TrainingPlan, TrainingSettingsInput
from skrita.worker import Worker

AS_OF = date(2026, 4, 15)
TIMEZONE = "America/Denver"
CENTRE = (45.55, -113.35)
BASE_M = 1850
STEP_S = 5
FETCHED_AT = "2026-04-15T19:10:00+00:00"


@dataclass(frozen=True)
class Route:
    name: str | None  # None: left unnamed, so the app titles it by its Garmin sport
    sport: str
    display: str | None  # Garmin's narrower activity type
    kind: str  # "loop" or "out_and_back"
    length_m: float
    origin_km: tuple[float, float]  # trailhead east/north of CENTRE
    bearing: float
    heights: tuple[tuple[float, float], ...]  # fraction of the course, metres above the start
    speed: float  # flat speed in m/s (rides use power instead)
    heart: int
    laps: int = 1


ROUTES = {
    "ridge": Route(
        "Paper Moon ridge ride", "cycling", "mountain_biking", "loop", 15200, (13, -3), 0.4,
        ((0, 0), (0.08, 12), (0.27, 205), (0.42, 85), (0.62, 330), (0.70, 262), (0.76, 300), (1, 0)),
        0, 142,
    ),
    "valley": Route(
        "Lantern Valley loop", "cycling", None, "loop", 34500, (2, -5), 1.1,
        ((0, 0), (0.15, 70), (0.3, 25), (0.52, 185), (0.68, 80), (0.8, 120), (1, 0)), 0, 136,
    ),
    "kettle": Route(
        "Copper Kettle climb", "cycling", "road_biking", "out_and_back", 26000, (4, 3), 2.2,
        ((0, 0), (0.12, 25), (0.5, 470)), 0, 140,
    ),
    "river": Route(
        "Tin Whistle river run", "running", None, "out_and_back", 8300, (0, 0), 0.2,
        ((0, 0), (0.2, 9), (0.35, 4), (0.5, 16)), 3.0, 144,
    ),
    "teapot": Route(
        "Blue Teapot tempo", "running", None, "loop", 10800, (1, 1), 2.7,
        ((0, 0), (0.2, 22), (0.45, 6), (0.7, 38), (1, 0)), 3.35, 160,
    ),
    "thimble_run": Route(
        "Thimble Hill trail run", "running", "trail_running", "loop", 11400, (-3, -2), 1.9,
        ((0, 0), (0.3, 235), (0.48, 120), (0.66, 290), (1, 0)), 2.75, 150,
    ),
    "thimble_hike": Route(
        "Thimble Hill lookout", "hiking", None, "out_and_back", 8600, (-3, -2), 1.3,
        ((0, 0), (0.1, 30), (0.5, 455)), 1.4, 112,
    ),
    "snowglobe": Route(
        "Snowglobe ski track", "cross_country_skiing", None, "loop", 5100, (3, -1), 0.9,
        ((0, 0), (0.2, 38), (0.4, 10), (0.65, 46), (1, 0)), 4.1, 150, laps=3,
    ),
    "tour": Route(
        None, "alpine_skiing", "backcountry_skiing", "loop", 9800, (18, 5), 0.0,
        ((0, 0), (0.29, 560), (0.43, 180), (0.63, 610), (0.80, 60), (1, 0)), 1.2, 128,
    ),
}  # fmt: skip


def schedule() -> list[tuple[date, str]]:
    """A year of outings: sparse until January 2026, then two to four a week."""
    outings = [
        (date(2025, 4, 15), "ridge"),
        (date(2025, 5, 10), "valley"),
        (date(2025, 5, 31), "thimble_hike"),
        (date(2025, 6, 14), "ridge"),
        (date(2025, 7, 5), "kettle"),
        (date(2025, 7, 19), "thimble_run"),
        (date(2025, 8, 9), "thimble_hike"),
        (date(2025, 8, 30), "ridge"),
        (date(2025, 9, 20), "valley"),
        (date(2025, 10, 11), "teapot"),
        (date(2025, 11, 8), "river"),
        (date(2025, 12, 13), "snowglobe"),
    ]
    winter = date(2026, 1, 19)  # Mondays
    for week in range(7):
        if week == 3:
            continue  # a rest week breaks the streak
        monday = winter + timedelta(days=7 * week)
        outings.append((monday + timedelta(days=1), "teapot" if week % 3 == 2 else "river"))
        if week % 3 != 2:
            outings.append((monday + timedelta(days=3), "snowglobe"))
        outings.append((monday + timedelta(days=5), "tour" if week % 2 == 0 else "snowglobe"))
        if week % 4 == 1:
            outings.append((monday + timedelta(days=6), "thimble_hike"))
    spring = winter + timedelta(days=49)
    saturdays = ("tour", "thimble_run", "ridge", "thimble_run", "ridge")
    for week in range(5):
        monday = spring + timedelta(days=7 * week)
        outings.append((monday + timedelta(days=1), "river" if week % 2 == 0 else "teapot"))
        outings.append((monday + timedelta(days=3), "kettle" if week % 2 == 0 else "valley"))
        outings.append((monday + timedelta(days=5), saturdays[week]))
        if week % 2 == 1:
            outings.append((monday + timedelta(days=6), "valley" if week == 3 else "thimble_hike"))
    outings += [(date(2026, 4, 14), "river"), (AS_OF, "ridge")]
    return sorted(outings)


def smooth(points, x: float) -> float:
    """Cosine interpolation between control points, so slopes start and end at zero."""
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x <= x1:
            return y0 + (y1 - y0) * (1 - cos(pi * (x - x0) / (x1 - x0))) / 2
    return points[-1][1]


def wobble(t: float, seed: float) -> float:
    """Smooth, repeatable variation of roughly -1 to 1."""
    return (
        0.5 * sin(t / 47 + seed * 1.7) + 0.3 * sin(t / 19 + seed * 2.9) + 0.2 * sin(t / 173 + seed)
    )


class Course:
    """A route as distance -> east, north (metres) and height above the trailhead."""

    def __init__(self, route: Route, laps: int):
        self.route, self.laps = route, laps
        out = route.kind == "out_and_back"
        shape = []
        for i in range(1201):
            u = i / 1200
            if out:
                x, y = u, 0.11 * sin(2.1 * pi * u) + 0.035 * sin(6.3 * pi * u + route.bearing)
                y += 0.011 * sin(17 * pi * u) + 0.004 * sin(43 * pi * u + route.bearing)
            else:
                a = 2 * pi * u
                r = 1 + 0.24 * sin(2 * a + route.bearing) + 0.12 * sin(3 * a) + 0.05 * sin(7 * a)
                r += 0.022 * sin(16 * a + route.bearing) + 0.009 * sin(37 * a)
                x, y = r * cos(a) * 1.35, r * sin(a)
            c, s = cos(route.bearing), sin(route.bearing)
            shape.append((x * c - y * s, x * s + y * c))
        marks = [0.0]
        for (x0, y0), (x1, y1) in zip(shape, shape[1:], strict=False):
            marks.append(marks[-1] + hypot(x1 - x0, y1 - y0))
        self.half = route.length_m / 2 if out else route.length_m
        scale = self.half / marks[-1]
        x0, y0 = shape[0]
        self.points = [((x - x0) * scale, (y - y0) * scale) for x, y in shape]
        self.marks = [m * scale for m in marks]
        self.length = route.length_m * laps

    def at(self, distance: float) -> tuple[float, float, float]:
        route = self.route
        along = min(distance, self.length) % route.length_m
        if distance >= self.length:
            along = route.length_m
        if route.kind == "out_and_back" and along > self.half:
            along = route.length_m - along
        height = smooth(route.heights, along / route.length_m)
        # Small rolls keep the profile from looking drawn; they vanish at the trailhead.
        height += 2.2 * sin(along / 160) * min(1, along / 400, (route.length_m - along) / 400)
        i = min(len(self.marks) - 2, max(0, bisect_right(self.marks, along) - 1))
        f = (along - self.marks[i]) / (self.marks[i + 1] - self.marks[i])
        (xa, ya), (xb, yb) = self.points[i], self.points[i + 1]
        return xa + (xb - xa) * f, ya + (yb - ya) * f, height


def ride_speed(power: float, grade: float, resistance: float, fastest: float) -> float:
    """Steady speed where 82 kg of rider and bike balances the given power."""
    low, high = 0.8, fastest  # the rider brakes above `fastest`
    for _ in range(24):
        v = (low + high) / 2
        need = 82 * 9.81 * (grade + resistance) * v + 0.2 * v**3
        low, high = (v, high) if need < power else (low, v)
    return low


def foot_speed(route: Route, grade: float) -> float:
    if route.sport == "hiking":  # Tobler's hiking function
        return route.speed * exp(-3.5 * abs(grade + 0.05)) * 1.19
    if route.sport == "alpine_skiing":
        if grade < -0.05:
            return 5.6
        return min(route.speed, 0.155 / max(grade, 0.05))
    if grade >= 0:
        return route.speed / (1 + 3.4 * grade + 14 * grade * grade)
    glide = 4.5 if route.sport == "cross_country_skiing" else 1.4
    return route.speed * min(1.7, 1 - glide * grade)


def simulate(index: int, day: date, key: str) -> dict:
    """One outing as evenly spaced samples. Form improves slowly through the season."""
    route = ROUTES[key]
    weeks = (day - date(2026, 1, 5)).days / 7
    form = 1 + 0.0055 * weeks if weeks > 0 else 1 + 0.02 * sin(index)
    form += 0.018 * sin(index * 2.3)
    if day == AS_OF:
        form += 0.03  # the newest ride, shown first, sets a few records
    laps = 2 + index % 2 if route.laps > 1 else 1
    course = Course(route, laps)
    # 13:30-16:00 UTC is a Mountain-time morning in winter and summer.
    start = datetime(day.year, day.month, day.day, 13, 30, tzinfo=UTC)
    start += timedelta(minutes=(index * 37) % 151, seconds=(index * 13) % 60)
    offset = (2.4 * sin(index * 1.9), 2.4 * cos(index * 2.7))  # GPS bias of this outing
    # A break on the highest point splits the recording, as a stopped watch does.
    pause_at = {"thimble_hike": 0.5, "tour": 0.63}.get(key, 2) * course.length
    steep = 110 if route.sport in {"hiking", "alpine_skiing"} else 170
    samples, distance, second, heart = [], 0.0, 0, route.heart - 34.0
    pauses = []
    while True:
        x, y, z = course.at(distance)
        ahead = course.at(min(course.length, distance + 25))[2]
        behind = course.at(max(0, distance - 25))[2]
        grade = (ahead - behind) / 50
        x += offset[0] + 0.8 * sin(second / 61 + index)
        y += offset[1] + 0.8 * cos(second / 53 + index)
        power = cadence = None
        if route.sport == "cycling":
            target = 182 + 34 * wobble(second, index)
            if key == "kettle" and grade > 0.015:
                target = 226 + 14 * wobble(second, index)  # the threshold effort
            elif grade > 0.03:
                target += 46
            elif grade < -0.02:
                target = max(0, 95 + 900 * (grade + 0.02) + 45 * wobble(second, index))
            sprint = distance - 0.88 * course.length
            if 0 < sprint < 170:
                target = 640 + 40 * sin(index) - 1.9 * sprint
            power = max(0, round(target * form))
            fastest = (10.4 if key == "ridge" else 14.2) * form
            fastest *= 1 + 0.12 * wobble(second, index + 2)
            speed = ride_speed(power, grade, 0.019 if key == "ridge" else 0.006, fastest)
            cadence = 0 if power < 40 else round(84 + 7 * wobble(second, index + 5) - 110 * grade)
            strain = (power - 150) * 0.24
        else:
            speed = foot_speed(route, grade) * form * (1 + 0.035 * wobble(second, index))
            strain = steep * max(0, grade) - 60 * max(0, -grade) + 6 * wobble(second, index + 3)
            if route.sport == "running":
                cadence = round(84 + 2.5 * wobble(second, index + 5) - 14 * max(0, grade))
            if route.sport == "alpine_skiing" and grade < -0.05:
                strain = -6
        goal = route.heart + strain + 7 * distance / course.length
        heart += (goal - heart) * (1 - exp(-STEP_S / 45))
        samples.append(
            dict(
                time=start + timedelta(seconds=second),
                latitude=CENTRE[0] + (route.origin_km[1] * 1000 + y) / 111195,
                longitude=CENTRE[1]
                + (route.origin_km[0] * 1000 + x) / (111195 * cos(radians(CENTRE[0]))),
                altitude=round(BASE_M + z + 0.3 * sin(second / 37), 1),
                distance=round(distance, 1),
                speed=round(speed, 2),
                heart=round(min(182, heart)),
                power=power,
                cadence=cadence,
                part=len(pauses),
            )
        )
        if distance >= course.length:
            break
        if distance >= pause_at:
            pause_at = 2 * course.length
            pauses.append((second, second + 480 + 60 * (index % 4)))
            second = pauses[-1][1]
        else:
            second += STEP_S
            distance = min(course.length, distance + speed * STEP_S)
    return dict(route=route, key=key, day=day, start=start, samples=samples, pauses=pauses)


def laps_of(outing: dict) -> list[tuple[dict, dict]]:
    """First and last sample of each lap: a mile on foot, five on a bike, a circuit on skis."""
    route, samples = outing["route"], outing["samples"]
    every = {
        "running": 1609.344,
        "cycling": 8046.72,
        "cross_country_skiing": route.length_m,
    }.get(route.sport)
    marks = [samples[0]]
    for sample in samples:
        left = samples[-1]["distance"] - sample["distance"]
        if every and left > 60 and sample["distance"] >= every * len(marks):
            marks.append(sample)
    return list(zip(marks, [*marks[1:], samples[-1]], strict=True))


def fit(outing: dict) -> bytes:
    """The outing as a device recording. Its name is added later, as a person would."""
    encoder, route = Encoder(), outing["route"]
    samples, start = outing["samples"], outing["start"]
    end = samples[-1]["time"]

    def write(kind, **values):
        values = {k: v for k, v in values.items() if v is not None}
        encoder.on_mesg(Profile["mesg_num"][kind], values)

    def totals(first: dict, last: dict) -> dict:
        elapsed = (last["time"] - first["time"]).total_seconds()
        paused = sum(b - a for a, b in outing["pauses"]) if last["part"] > first["part"] else 0
        return dict(
            start_time=first["time"],
            timestamp=last["time"],
            total_elapsed_time=elapsed,
            total_timer_time=elapsed - paused,
            total_distance=last["distance"] - first["distance"],
        )

    write("FILE_ID", type="activity", manufacturer="development", product=1, time_created=start)
    write("EVENT", timestamp=start, event="timer", event_type="start")
    part = 0
    for p, following in zip(samples, [*samples[1:], None], strict=True):
        if p["part"] != part:
            part = p["part"]
            write("EVENT", timestamp=p["time"], event="timer", event_type="start")
        write(
            "RECORD",
            timestamp=p["time"],
            position_lat=int(p["latitude"] / 180 * 2**31),
            position_long=int(p["longitude"] / 180 * 2**31),
            distance=p["distance"],
            enhanced_altitude=p["altitude"],
            enhanced_speed=p["speed"],
            heart_rate=p["heart"],
            cadence=p["cadence"],
            power=p["power"],
        )
        if following and following["part"] != part:
            write("EVENT", timestamp=p["time"], event="timer", event_type="stop_all")
    laps = laps_of(outing)
    for first, last in laps:
        write("LAP", **totals(first, last))
    write("EVENT", timestamp=end, event="timer", event_type="stop_all")
    whole = totals(samples[0], samples[-1])
    write(
        "SESSION",
        **whole,
        sport=route.sport,
        sub_sport={
            "mountain_biking": "mountain",
            "road_biking": "road",
            "trail_running": "trail",
            "backcountry_skiing": "backcountry",
        }.get(route.display),
        total_calories=round(whole["total_timer_time"] / 3600 * 9 * (route.heart - 80)),
        first_lap_index=0,
        num_laps=len(laps),
    )
    return bytes(encoder.close())


def device_detail(outing: dict, index: int) -> dict:
    """Garmin's own per-activity numbers, as its detail endpoint names them."""
    route, samples = outing["route"], outing["samples"]
    hours = len(samples) * STEP_S / 3600
    beats = sum(p["heart"] for p in samples) / len(samples)
    effort = max(0.2, (beats - 95) / 60)
    summary = {
        "trainingEffect": round(min(4.9, 1.6 + 1.7 * effort * hours**0.4), 1),
        "anaerobicTrainingEffect": round(max(0, 0.4 + 1.6 * (effort - 0.6)), 1),
        "activityTrainingLoad": round(105 * effort * hours),
        "beginPotentialStamina": 96 - index % 7,
        "endPotentialStamina": round(max(18, 92 - 38 * effort * hours)),
        "differenceBodyBattery": -round(min(60, 5 + 17 * effort * hours)),
        "averageTemperature": round(
            6 - 15 * cos(2 * pi * outing["day"].timetuple().tm_yday / 365), 1
        ),
        "trainingEffectLabel": "TEMPO" if beats > 151 else "AEROBIC_BASE",
    }
    detail = {"summaryDTO": summary}
    if route.sport == "running":
        pace = samples[-1]["distance"] / (hours * 3600)
        summary |= {
            "strideLength": round(pace / (84 / 30) * 100, 1),
            "verticalOscillation": 8.6,
            "verticalRatio": round(8.6 / (pace / (84 / 30) * 100) * 100, 1),
            "groundContactTime": 256 - index % 9,
            "steps": round(hours * 3600 * 84 / 30),
        }
        walk = 180 + 20 * (index % 5)
        if outing["key"] == "thimble_run":
            detail["splitSummaries"] = [
                {"splitType": "RWD_RUN", "duration": hours * 3600 - walk, "distance": 11150},
                {"splitType": "RWD_WALK", "duration": walk, "distance": 250},
            ]
    if route.sport == "cycling":
        summary |= {"leftBalance": 49.4 + index % 3 / 5, "normalizedPower": 201 + index % 11}
        summary["rightBalance"] = round(100 - summary["leftBalance"], 1)
    if route.display == "mountain_biking":
        summary |= {"grit": 41.2 + index % 5, "avgFlow": 5.1 - index % 4 / 5, "jumpCount": 3}
    return detail


def seed_garmin(library: Library, imports: list[tuple[str, dict, int]]):
    """Provider summaries, activity details and about four years of daily readings."""
    archive = GarminArchive(library)
    kinds = {"cross_country_skiing": "cross_country_skiing_ws"}
    with library.db.transaction() as c:
        for import_hash, outing, index in imports:
            kind = outing["route"].display or kinds.get(
                outing["route"].sport, outing["route"].sport
            )
            c.execute(
                "INSERT INTO sources VALUES('garmin','fictional',?,?,?)",
                (f"fictional-{index}", import_hash, FETCHED_AT),
            )
            c.execute(
                "INSERT INTO provider_summaries VALUES('garmin','fictional',?,?,?)",
                (f"fictional-{index}", json.dumps({"activityType": {"typeKey": kind}}), FETCHED_AT),
            )
    for _, outing, index in imports:
        body = json.dumps(device_detail(outing, index)).encode()
        archive._store(BY_NAME["activity"], f"fictional-{index}", 200, body)

    active = {outing["day"]: outing for _, outing, _ in imports}
    windows = {}
    for back in range(365 * 4):
        day = AS_OF - timedelta(days=back)
        if back in (9, 22) or 700 <= back <= 726:
            continue  # days without the watch
        season = sin(2 * pi * (day.timetuple().tm_yday - 100) / 365)
        tired = 1 if day - timedelta(days=1) in active else 0
        noise = wobble(back * 97, 1.3)
        weekend = day.weekday() >= 5
        midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
        asleep = midnight - timedelta(minutes=80 + 45 * wobble(back * 53, 0.9) - 25 * weekend)
        sleep = 25900 + 1900 * wobble(back * 61, 2.2) + (2100 if weekend else 0) + 900 * tired
        windows.setdefault(window_start(day).isoformat(), []).append(
            (
                {
                    "calendarDate": day.isoformat(),
                    "heartRate": {
                        "restingValue": round(50 - 2.5 * season + back / 420 + 2 * noise + tired)
                    },
                    "movement": {
                        "steps": {
                            "value": round(
                                8300
                                + 1500 * season
                                + 2300 * wobble(back * 83, 0.4)
                                + (5200 if day in active else 0)
                            )
                        }
                    },
                    "stress": {"avgLevel": round(29 + 8 * noise - (5 if weekend else 0))},
                    "bodyBattery": {
                        "latestValue": round(52 + 17 * wobble(back * 71, 3) - 5 * tired)
                    },
                },
                {
                    "calendarDate": day.isoformat(),
                    "sleepTimeSeconds": round(sleep),
                    "sleepStartTimestampLocal": round(asleep.timestamp()) * 1000,
                    "sleepScores": {
                        "overall": {"value": round(min(96, 78 + (sleep - 26500) / 260))}
                    },
                },
                {
                    "calendarDate": day.isoformat(),
                    "lastNightAvg": round(61 + 5 * season - 5 * noise - 4 * tired),
                },
                {
                    "generic": {
                        "calendarDate": day.isoformat(),
                        "vo2MaxPreciseValue": round(49 + 1.4 * season + 0.4 * noise, 1),
                    }
                },
            )
        )
    for start, rows in windows.items():
        daily, sleep, hrv, fitness = (list(column) for column in zip(*rows, strict=True))
        for name, body in (
            ("daily-summaries", {"data": daily}),
            ("sleep-summaries", sleep),
            ("hrv-summaries", {"hrvSummaries": hrv}),
            ("vo2-max", fitness),
        ):
            archive._store(BY_NAME[name], start, 200, json.dumps(body).encode())
    with library.db.transaction() as c:
        c.execute("UPDATE garmin_data SET fetched_at=?", (FETCHED_AT,))


def seed_demo_library(library: Library, suggestions: int = 4):
    """Fill an empty library, save three segments and scan it for repeated stretches."""
    library.training.update_settings(
        TrainingSettingsInput(
            expected_revision=0,
            plan=TrainingPlan(
                timezone=TIMEZONE,
                profiles=[{"effective_from": "2025-01-01", "resting_bpm": 50, "maximum_bpm": 186}],
            ),
        )
    )
    library.power.set_ftp(FtpProfile(effective_from=date(2025, 1, 1), ftp_w=205))
    library.power.set_ftp(FtpProfile(effective_from=date(2026, 3, 1), ftp_w=220))
    imports = []
    for index, (day, key) in enumerate(schedule()):
        outing = simulate(index, day, key)
        result = library.submit(fit(outing), f"fictional-{index}.fit", provider="demo")
        imports.append((result["import_hash"], outing, index))
    worker = Worker(library)
    worker.drain()

    def activity_of(import_hash: str) -> str:
        with library.db.connect() as c:
            row = c.execute("SELECT id FROM activities WHERE import_hash=?", (import_hash,))
            return row.fetchone()[0]

    for import_hash, outing, _ in imports:
        if name := outing["route"].name:
            library.update_metadata(
                activity_of(import_hash), MetadataPatch(expected_revision=0, name=name)
            )
    worker.drain()
    with library.db.transaction() as c:
        # Routes were matched before the renames, so they still carry the device's titles.
        c.execute(
            """UPDATE routes SET name=(SELECT max(o.name) FROM activity_overrides o
            JOIN route_members m USING (activity_id) WHERE m.route_id=routes.id)"""
        )
    seed_garmin(library, imports)

    def segment(key: str, begin: float, finish: float, name: str):
        """Save part of the latest outing on a route, by course distance in metres."""
        import_hash, outing, _ = next(i for i in reversed(imports) if i[1]["key"] == key)
        marks = [p["distance"] for p in outing["samples"]]
        library.create_segment(
            activity_of(import_hash), bisect_right(marks, begin), bisect_right(marks, finish), name
        )

    segment("ridge", 6500, 9350, "Paper Moon second climb")
    segment("kettle", 3900, 12700, "Copper Kettle to the top")
    segment("snowglobe", 2150, 3200, "Snowglobe long hill")
    worker.drain()

    root = library.settings.data_dir
    scan(root, workers=1)
    # Keep the most repeated suggestion of each sport, so the bundle stays small.
    path = root / "discovery" / REPORT_FILE
    report = json.loads(path.read_bytes())
    ranked = sorted(report["suggestions"], key=lambda s: (-len(s["activity_ids"]), s["id"]))
    first = [
        s
        for i, s in enumerate(ranked)
        if s["sport"] not in {other["sport"] for other in ranked[:i]}
    ]
    report["suggestions"] = first[:suggestions]
    report["generated_at"] = FETCHED_AT
    atomic_write(path, json.dumps(report).encode())
