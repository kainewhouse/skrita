"""Local discovery of repeated, directed sections. Never writes to the activity DB."""

import gzip
import json
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

from skrita.analysis import location, speed_ceiling, valid_dt
from skrita.geo import haversine
from skrita.storage import Archive, atomic_write, digest

DISCOVERY_VERSION = "1.1.0"
SKETCH_VERSION = "1.0.0"
REPORT_FILE = "report-1.1.json"
SOURCE_SQL = """SELECT id,sport,stream_path,stream_hash,start FROM activities
                WHERE deleted_at IS NULL ORDER BY start DESC,id"""


def sources(root):
    from contextlib import closing

    with closing(
        sqlite3.connect((root / "library.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(SOURCE_SQL)]


def sketch(activity, sport):
    """Thin by distance within plausible, timed parts. Preserve raw sample indices."""
    if "non_monotonic_timestamps" in activity.warnings:
        return []
    blocks = []
    block = []
    ceiling = speed_ceiling(sport)
    previous = None
    distance = 0
    for i, sample in enumerate(activity.samples):
        point = location(sample)
        dt = valid_dt(previous, sample) if previous and point else None
        step = haversine(location(previous), point) if dt else 0
        if not dt or step > ceiling * dt:
            if block and block[-1][3] >= 300:
                blocks.append(block)
            block = []
            distance = 0
        else:
            distance += step
        previous = sample if point and sample.time else None
        if previous and (not block or distance >= block[-1][3] + 18):
            block.append(
                [i, *point, round(distance, 2), sample.altitude_m, sample.time.timestamp()]
            )
    if block and block[-1][3] >= 300:
        blocks.append(block)
    return blocks


def _sketch_file(args):
    root, row = args
    cache = (
        root
        / "discovery"
        / "sketches"
        / digest(f"{SKETCH_VERSION}:{row['sport']}:{row['stream_hash']}".encode())
    )
    if not cache.exists():
        activity = Archive(root).read_activity(row["stream_path"], row["stream_hash"])
        data = sketch(activity, row["sport"])
        atomic_write(cache, gzip.compress(json.dumps(data).encode(), compresslevel=1, mtime=0))
    return cache


def prepare(root: Path, rows, workers=3):
    args = [(root, row) for row in rows]
    if workers == 1:
        return list(map(_sketch_file, args))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_sketch_file, args, chunksize=5))


def windows(block):
    """Seed repeated stretches at several scales, away from pauses and sharp endpoints."""
    from bisect import bisect_left

    distances = [p[3] for p in block]
    for i in range(3, len(block) - 3, 4):
        for span in (500, 1100, 2300):
            j = bisect_left(distances, distances[i] + span)
            if j >= len(block) - 3:
                break
            a, b = block[i], block[j]
            if b[5] - a[5] < 30 or b[3] - a[3] > span * 1.1:
                continue
            if any(
                block[k + 2][5] - block[k - 2][5] > 100
                or haversine(block[k - 2][1:3], block[k + 2][1:3])
                < 0.82 * (distances[k + 2] - distances[k - 2])
                for k in (i, j)
            ):
                continue
            mid = block[bisect_left(distances, distances[i] + span / 2)]
            yield i, j, span, mid


def _keys(a, mid, b, span):
    # Offset coarse grids avoid many arbitrary cell-edge splits. These are votes,
    # never matches. A turn or parallel path must still pass the full matcher.
    for delta in (0, 0.5):
        yield (span, delta, *(int(x * 650 + 60000 + delta) for p in (a, mid, b) for x in p[1:3]))


def hypotheses(blocks, limit=16):
    """Each recording gets one vote per oriented three-point fingerprint."""
    buckets = {}
    for k, (owner, block) in enumerate(blocks):
        for i, j, span, mid in windows(block):
            for key in _keys(block[i], mid, block[j], span):
                buckets.setdefault(key, {}).setdefault(owner, (k, i, j))
    ranked = []
    for votes in buckets.values():
        if len(votes) < 3:
            continue
        # Anchor on the actual path closest to the median endpoints. A lone
        # nearby parallel path must not displace a well-supported reference.
        endpoints = {
            owner: (*blocks[k][1][i][1:3], *blocks[k][1][j][1:3])
            for owner, (k, i, j) in votes.items()
        }
        center = tuple(map(median, zip(*endpoints.values(), strict=True)))
        owner = min(
            endpoints,
            key=lambda n: sum((u - v) ** 2 for u, v in zip(endpoints[n], center, strict=True)),
        )
        k, i, j = votes[owner]
        block = blocks[k][1]
        a, b = block[i], block[j]
        length = b[3] - a[3]
        rise = b[4] - a[4] if a[4] is not None and b[4] is not None else None
        if haversine(a[1:3], b[1:3]) < 60:
            kind = "circuit"
        elif rise is not None and abs(rise) >= max(20, length * 0.03):
            kind = "climb" if rise > 0 else "descent"
        else:
            kind = "stretch"
        weight = len(votes) * (length / 500) ** 0.38
        if kind != "stretch":
            weight *= 1.4
        ranked.append((weight, kind, votes, owner))
    picked = []
    # Budget by terrain as well as popularity so a busy flat path cannot crowd out climbs.
    counts = {}
    for _weight, kind, votes, owner in sorted(ranked, key=lambda r: -r[0]):
        if counts.get(kind, 0) >= limit // 2:
            continue
        k, i, j = votes[owner]
        section = blocks[k][1][i : j + 1]
        if any(overlapping(section, other[0]) for other in picked):
            continue
        counts[kind] = counts.get(kind, 0) + 1
        picked.append((section, kind, votes, owner))
        if len(picked) == limit:
            break
    return picked


def overlapping(a, b):
    """Suppress spatial copies (including opposite directions) for variety."""
    if len(a) > len(b):
        a, b = b, a
    if haversine(a[0][1:3], b[0][1:3]) > 5200:
        return False
    # Coarse samples are sufficient for diversity, not validation.
    return (
        sum(any(haversine(p[1:3], q[1:3]) < 90 for q in b[::4]) for p in a[:: max(1, len(a) // 8)])
        >= 4
    )


def _verify(args):
    from skrita.matching import match_segment

    root, row, checks = args
    activity = Archive(root).read_activity(row["stream_path"], row["stream_hash"])
    activity = activity.model_copy(update={"sport": row["sport"]})
    found = {}
    for key, ref in checks:
        # Voting is per outing, but the owner's results should include every lap.
        traversals = [
            dict(
                activity_id=row["id"],
                start=m.start.isoformat(),
                end=m.end.isoformat(),
                elapsed_s=m.elapsed_s,
                distance_m=m.distance_m,
                uncertainty_s=m.uncertainty_s,
            )
            for m in match_segment(activity, ref)
            if m.eligible and m.elapsed_s >= 30
        ]
        if traversals:
            found[key] = traversals
    return found


def _item(row, members, kind, points, distance, rise=None, start=None, end=None):
    from skrita.geo import resample

    years = [int(r["start"][:4]) for r in members if r["start"]]
    return dict(
        id=digest(f"{row['id']}:{start}:{end}:{kind}".encode())[:24],
        sport=row["sport"],
        kind=kind,
        activity_id=row["id"],
        stream_hash=row["stream_hash"],
        start_index=start,
        end_index=end,
        distance_m=round(distance, 1),
        rise_m=round(rise, 1) if rise is not None else None,
        activity_ids=[r["id"] for r in members],
        first_year=min(years, default=None),
        last_year=max(years, default=None),
        points=[dict(latitude=lat, longitude=lon) for lat, lon in resample(points, 12, 160)],
    )


def suggestions(root, rows, files, workers=3):
    from collections import defaultdict

    from skrita.geo import cumulative

    usable = set()
    results = []
    for sport in sorted({r["sport"] for r in rows}):
        blocks = []
        for index, row in enumerate(rows):
            if row["sport"] != sport:
                continue
            for block in json.loads(gzip.decompress(files[index].read_bytes())):
                blocks.append((index, block))
                usable.add(index)
        if not blocks:
            continue
        checks = defaultdict(list)
        seeds = []
        for section, kind, votes, owner in hypotheses(blocks):
            # Avoid automatically suggesting ski lifts as climbs.
            if sport in ("alpine_skiing", "snowboarding") and kind == "climb":
                continue
            row = rows[owner]
            src = Archive(root).read_activity(row["stream_path"], row["stream_hash"])
            a, b = section[0], section[-1]
            reference = [location(sample) for sample in src.samples[a[0] : b[0] + 1]]
            rise = b[4] - a[4] if a[4] is not None and b[4] is not None else None
            key = len(seeds)
            seeds.append((owner, kind, reference, cumulative(reference)[-1], rise, a[0], b[0]))
            for index in votes:
                checks[index].append((key, reference))
        if not seeds:
            continue
        args = [(root, rows[index], work) for index, work in checks.items()]
        if workers == 1:
            answers = list(map(_verify, args))
        else:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                answers = list(pool.map(_verify, args, chunksize=4))
        for key, (owner, kind, reference, length, rise, start, end) in enumerate(seeds):
            hits = sorted(i for i, found in zip(checks, answers, strict=True) if key in found)
            if owner not in hits or len(hits) < 3:
                continue
            item = _item(
                rows[owner], [rows[i] for i in hits], kind, reference, length, rise, start, end
            )
            item["traversals"] = [t for answer in answers for t in answer.get(key, [])]
            for t in item["traversals"]:
                t["id"] = digest(f"{item['id']}:{t['activity_id']}:{t['start']}".encode())[:24]
            results.append(item)
    return sorted(results, key=lambda r: -len(r["activity_ids"])), len(usable)


def signature(row):
    return digest(f"{row['stream_hash']}:{row['sport']}".encode())


def scan(root, workers=3):
    from skrita.jobs import now_iso
    from skrita.matching import MATCH_VERSION

    rows = sources(root)
    files = prepare(root, rows, workers)
    candidates, usable = suggestions(root, rows, files, workers)
    report = dict(
        version=DISCOVERY_VERSION,
        match_version=MATCH_VERSION,
        generated_at=now_iso(),
        scanned_count=len(rows),
        usable_count=usable,
        inputs={r["id"]: signature(r) for r in rows},
        suggestions=candidates,
    )
    atomic_write(root / "discovery" / REPORT_FILE, json.dumps(report).encode())
    return dict(scanned=len(rows), usable=usable, suggestions=len(candidates))


def valid_suggestions(root, rows):
    """Check every contributor against the current snapshot before disclosing a result."""
    from skrita.matching import MATCH_VERSION

    path = root / "discovery" / REPORT_FILE
    report = {}
    if path.exists():
        report = json.loads(path.read_bytes())
        if (
            report.get("version") != DISCOVERY_VERSION
            or report.get("match_version") != MATCH_VERSION
        ):
            report = {}
    inputs = report.get("inputs", {})
    current = {key: signature(row) for key, row in rows.items()}
    report["stale"] = inputs != current
    report["suggestions"] = [
        item
        for item in report.get("suggestions", [])
        if all(key in current and current[key] == inputs.get(key) for key in item["activity_ids"])
    ]
    return report


def results(library):
    """Live repeat groups and only suggestions whose contributing sources still exist."""
    from skrita.matching import MATCH_VERSION

    routes = []
    with library.db.connect() as db:
        db.execute("BEGIN")
        rows = {r["id"]: dict(r) for r in db.execute(SOURCE_SQL)}
        groups = db.execute(
            """SELECT m.route_id,COUNT(*) AS n FROM route_members m
            JOIN activities a ON a.id=m.activity_id WHERE a.deleted_at IS NULL
            AND m.method_version=? GROUP BY m.route_id HAVING n>=2 ORDER BY n DESC,m.route_id LIMIT 100""",
            (MATCH_VERSION,),
        ).fetchall()
        for group in groups:
            members = [
                rows[r[0]]
                for r in db.execute(
                    """SELECT a.id FROM activities a
               JOIN route_members m ON m.activity_id=a.id WHERE m.route_id=? AND a.deleted_at IS NULL
               AND m.method_version=? ORDER BY a.start DESC,a.id""",
                    (group[0], MATCH_VERSION),
                )
            ]
            # Use a current member, never coordinates from a deleted route founder.
            route = db.execute("SELECT * FROM routes WHERE id=?", (group[0],)).fetchone()
            if route["reference_activity_id"] not in {r["id"] for r in members}:
                continue
            routes.append(
                _item(
                    rows[route["reference_activity_id"]],
                    members,
                    "route",
                    json.loads(route["geometry_json"]),
                    route["distance_m"],
                )
            )
    report = valid_suggestions(library.settings.data_dir, rows)
    items = report["suggestions"]
    for item in items:
        item.pop("traversals", None)
    for item in items + routes:
        months = [0] * 12
        item["activity_dates"] = []
        for activity_id in item["activity_ids"]:
            if start := rows[activity_id]["start"]:
                months[int(start[5:7]) - 1] += 1
                item["activity_dates"].append({"activity_id": activity_id, "start": start})
        item["month_counts"] = months
    return dict(
        activity_count=len(rows),
        scanned_count=report.get("scanned_count", 0),
        generated_at=report.get("generated_at"),
        usable_count=report.get("usable_count", 0),
        stale=report["stale"],
        routes=routes,
        suggestions=items,
    )


class DiscoveryScan:
    """One foreground-requested background scan per server, never a sync job."""

    def __init__(self, root):
        from threading import Lock

        self.root = root
        self.lock = Lock()
        self.running = False
        self.failed = False

    def start(self):
        from threading import Thread

        with self.lock:
            if not self.running:
                self.running = True
                self.failed = False
                Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            scan(self.root)
        except Exception:
            self.failed = True
        finally:
            self.running = False
