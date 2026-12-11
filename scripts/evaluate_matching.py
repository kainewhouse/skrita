"""Offline labeled matching evaluation; see docs/MATCHING_REVIEW.md.

No GPS is opened and no matcher is run. The optional exporter reads an explicit
SQLite database in read-only mode. Labels are never inferred from its results.
"""

import argparse
import json
import math
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

FORMAT_VERSION = 1
SCENARIOS = {
    "clean_repeat",
    "stops",
    "noisy_gps",
    "long_gap",
    "parallel",
    "reverse",
    "loop",
    "multiple_laps",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def instant(value):
    require(text(value), "Interval timestamps must be nonempty ISO 8601 strings")
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid interval timestamp") from None
    require(result.tzinfo is not None, "Interval timestamps need UTC offsets")
    return result


def interval(row):
    start, end = instant(row.get("start")), instant(row.get("end"))
    require(end > start, "Interval end must follow start")
    return start, end


def nonnegative(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def index_cases(document):
    require(isinstance(document, dict), "Input must be a JSON object")
    require(
        type(document.get("format_version")) is int
        and document["format_version"] == FORMAT_VERSION,
        "Unsupported format_version",
    )
    require(text(document.get("dataset_id")), "dataset_id is required")
    require(isinstance(document.get("cases"), list), "cases must be an array")
    result = {}
    for row in document["cases"]:
        require(isinstance(row, dict) and text(row.get("id")), "Each case needs an id")
        require(row["id"] not in result, "Duplicate case id")
        result[row["id"]] = row
    return result


def validate_labels(document):
    cases = index_cases(document)
    require(
        document.get("data_kind") in ("synthetic", "real"), "data_kind must be synthetic or real"
    )
    for row in cases.values():
        require(row.get("kind") in ("segment", "route"), "Unknown case kind")
        require(row.get("split") in ("tuning", "holdout"), "Choose tuning or holdout split")
        require(
            row.get("status") in ("reviewed", "uncertain"), "Choose reviewed or uncertain status"
        )
        require(
            text(row.get("activity_id")) and text(row.get("stream_hash")),
            "Activity provenance required",
        )
        scenarios = row.get("scenarios")
        require(
            isinstance(scenarios, list)
            and scenarios
            and all(isinstance(value, str) for value in scenarios)
            and set(scenarios) <= SCENARIOS,
            "Each case needs known scenarios",
        )
        if row["kind"] == "route":
            require(
                text(row.get("reference_activity_id")) and text(row.get("reference_stream_hash")),
                "Route reference provenance required",
            )
            require(
                type(row.get("same_route")) is bool
                or row["status"] == "uncertain"
                and row.get("same_route") is None,
                "Reviewed route label needs same_route boolean",
            )
            continue
        require(
            type(row.get("segment_version_id")) is int and row["segment_version_id"] > 0,
            "segment_version_id must be a positive database definition id",
        )
        require(isinstance(row.get("expected"), list), "Expected traversals must be an array")
        seen = set()
        for expected in row["expected"]:
            require(
                isinstance(expected, dict) and text(expected.get("id")), "Traversal id required"
            )
            require(expected["id"] not in seen, "Duplicate expected traversal id")
            seen.add(expected["id"])
            interval(expected)
            require(
                type(expected.get("clean")) is bool and type(expected.get("pr_eligible")) is bool,
                "Traversal clean and pr_eligible must be booleans",
            )
            require(
                nonnegative(expected.get("tolerance_s")), "Independent timing tolerance required"
            )
    return cases


def validate_results(labels, results):
    expected = validate_labels(labels)
    actual = index_cases(results)
    require(results["dataset_id"] == labels["dataset_id"], "dataset_id mismatch")
    require(set(expected) == set(actual), "Result cases must exactly cover the labeled dataset")
    for id_, label in expected.items():
        row = actual[id_]
        keys = ["kind", "activity_id", "stream_hash"] + (
            ["segment_version_id"]
            if label["kind"] == "segment"
            else ["reference_activity_id", "reference_stream_hash"]
        )
        require(
            all(row.get(key) == label[key] for key in keys),
            "Case provenance mismatch; refresh stale labels",
        )
        require(row.get("complete") is True, "Partial result exports cannot be evaluated")
        versions = row.get("method_versions")
        require(
            isinstance(versions, list) and all(text(value) for value in versions),
            "method_versions must retain stored provenance",
        )
        if label["kind"] == "route":
            require(
                "same_route" in row
                and (row["same_route"] is None or type(row["same_route"]) is bool),
                "Route result must be boolean or null when unclassified",
            )
            continue
        require(isinstance(row.get("efforts"), list), "efforts must be an array")
        seen = set()
        for effort in row["efforts"]:
            require(isinstance(effort, dict) and text(effort.get("id")), "Effort id required")
            require(effort["id"] not in seen, "Duplicate actual effort id")
            seen.add(effort["id"])
            interval(effort)
            require(
                type(effort.get("eligible")) is bool and type(effort.get("excluded")) is bool,
                "Effort eligible and excluded must be booleans",
            )
            require(
                nonnegative(effort.get("uncertainty_s")), "Reported uncertainty must be nonnegative"
            )
            rank = effort.get("rank")
            require(
                "rank" in effort and (rank is None or type(rank) is int and rank >= 1),
                "Effort rank must be current-library rank or null",
            )
    return expected, actual


def pair_intervals(expected, actual):
    """Maximum one-to-one boundary-compatible assignment, with deterministic ties.

    Matcher uncertainty never expands independently chosen label tolerance.
    Augmenting paths prevent a greedy nearest pairing from losing a valid lap.
    """
    adjacency = []
    for label in expected:
        start, end = interval(label)
        candidates = []
        for index, effort in enumerate(actual):
            first, last = interval(effort)
            errors = abs((first - start).total_seconds()), abs((last - end).total_seconds())
            if max(errors) <= label["tolerance_s"]:
                candidates.append((sum(errors), effort["id"], index))
        adjacency.append([item[2] for item in sorted(candidates)])
    matched = {}

    def assign(index, visited):
        for candidate in adjacency[index]:
            if candidate in visited:
                continue
            visited.add(candidate)
            if candidate not in matched or assign(matched[candidate], visited):
                matched[candidate] = index
                return True
        return False

    for index in sorted(range(len(expected)), key=lambda i: expected[i]["id"]):
        assign(index, set())
    return matched  # actual index -> expected index


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def evaluate(labels, results):
    expected_cases, actual_cases = validate_results(labels, results)
    report = {
        "format_version": FORMAT_VERSION,
        "dataset_id": labels["dataset_id"],
        "data_kind": labels["data_kind"],
        "real_data_gate_established": False,
        "cases": [],
        "splits": {},
    }
    for split in ("tuning", "holdout"):
        segment, route = Counter(), Counter()
        covered = set()
        uncertain = 0
        for id_ in sorted(expected_cases):
            label, actual = expected_cases[id_], actual_cases[id_]
            if label["split"] != split:
                continue
            if label["status"] == "uncertain":
                uncertain += 1
                report["cases"].append(
                    {"id": id_, "split": split, "status": "uncertain", "scored": False}
                )
                continue
            if label["kind"] == "route":
                predicted, truth = actual["same_route"], label["same_route"]
                route["reviewed_pairs"] += 1
                route["unclassified"] += predicted is None
                route["correct"] += predicted is not None and predicted == truth
                route["true_positive"] += predicted is True and truth
                route["false_positive"] += predicted is True and not truth
                route["false_negative"] += truth and predicted is not True
                report["cases"].append(
                    {
                        "id": id_,
                        "split": split,
                        "kind": "route",
                        "expected": truth,
                        "actual": predicted,
                    }
                )
                continue
            covered.update(label["scenarios"])
            expected, efforts = label["expected"], actual["efforts"]
            paired = pair_intervals(expected, efforts)
            segment.update(
                {
                    "reviewed_cases": 1,
                    "expected": len(expected),
                    "detected": len(efforts),
                    "true_positive": len(paired),
                    "false_positive": len(efforts) - len(paired),
                    "false_negative": len(expected) - len(paired),
                    "clean_expected": sum(item["clean"] for item in expected),
                    "clean_eligible_expected": sum(
                        item["clean"] and item["pr_eligible"] for item in expected
                    ),
                    "lap_count_failures": int(len(expected) != len(efforts)),
                }
            )
            details = []
            for index, effort in enumerate(efforts):
                label_index = paired.get(index)
                truth = expected[label_index] if label_index is not None else None
                active = effort["eligible"] and not effort["excluded"]
                unsafe = truth is None or not truth["pr_eligible"]
                segment["eligible_detected"] += active
                segment["review_only_detected"] += not effort["eligible"]
                segment["excluded_detected"] += effort["excluded"]
                segment["false_eligible"] += active and unsafe
                segment["ranked_prs"] += effort["rank"] == 1
                segment["false_prs"] += effort["rank"] == 1 and (unsafe or not active)
                if truth is None:
                    continue
                segment["clean_detected"] += truth["clean"]
                segment["clean_eligible_matched"] += (
                    truth["clean"] and truth["pr_eligible"] and active
                )
                start, end = interval(truth)
                first, last = interval(effort)
                elapsed_error = abs(((last - first) - (end - start)).total_seconds())
                details.append(
                    {
                        "expected_id": truth["id"],
                        "effort_id": effort["id"],
                        "start_error_s": (first - start).total_seconds(),
                        "end_error_s": (last - end).total_seconds(),
                        "absolute_elapsed_error_s": elapsed_error,
                        "reported_uncertainty_s": effort["uncertainty_s"],
                        "elapsed_error_within_reported_uncertainty": elapsed_error
                        <= effort["uncertainty_s"],
                    }
                )
            report["cases"].append(
                {
                    "id": id_,
                    "split": split,
                    "kind": "segment",
                    "scored": True,
                    "matched": sorted(details, key=lambda row: row["expected_id"]),
                    "unmatched_expected": sorted(
                        expected[i]["id"] for i in range(len(expected)) if i not in paired.values()
                    ),
                    "unmatched_actual": sorted(
                        efforts[i]["id"] for i in range(len(efforts)) if i not in paired
                    ),
                }
            )
        keys = (
            "reviewed_cases",
            "expected",
            "detected",
            "true_positive",
            "false_positive",
            "false_negative",
            "clean_expected",
            "clean_detected",
            "clean_eligible_expected",
            "clean_eligible_matched",
            "lap_count_failures",
            "eligible_detected",
            "review_only_detected",
            "excluded_detected",
            "false_eligible",
            "ranked_prs",
            "false_prs",
        )
        segments = {key: segment[key] for key in keys}
        segments.update(
            {
                "precision": fraction(segment["true_positive"], segment["detected"]),
                "recall": fraction(segment["true_positive"], segment["expected"]),
                "clean_recall": fraction(segment["clean_detected"], segment["clean_expected"]),
                "clean_eligible_recall": fraction(
                    segment["clean_eligible_matched"], segment["clean_eligible_expected"]
                ),
            }
        )
        routes = {
            key: route[key]
            for key in (
                "reviewed_pairs",
                "unclassified",
                "correct",
                "true_positive",
                "false_positive",
                "false_negative",
            )
        }
        routes["precision"] = fraction(
            route["true_positive"], route["true_positive"] + route["false_positive"]
        )
        routes["recall"] = fraction(
            route["true_positive"], route["true_positive"] + route["false_negative"]
        )
        report["splits"][split] = {
            "segments": segments,
            "routes": routes,
            "uncertain_cases": uncertain,
            "scenarios": sorted(covered),
        }
    holdout = report["splits"]["holdout"]
    segments = holdout["segments"]
    failures, missing = [], []
    for key in ("false_prs", "false_eligible", "lap_count_failures"):
        if segments[key]:
            failures.append(key)
    for key in ("clean_recall", "clean_eligible_recall"):
        if segments[key] is None:
            missing.append(key)
        elif segments[key] < 0.95:
            failures.append(key)
    if not segments["ranked_prs"]:
        missing.append("no_ranked_pr_examples")
    if holdout["uncertain_cases"]:
        missing.append("unresolved_holdout_labels")
    missing.extend(f"scenario:{name}" for name in sorted(SCENARIOS - set(holdout["scenarios"])))
    report["gate3_sample_checks"] = {
        "status": "fail" if failures else "incomplete" if missing else "thresholds_pass",
        "split": "holdout",
        "failures": failures,
        "missing_evidence": missing,
        "requires_owner_review": True,
    }
    return report


def export_results(database, labels):
    """Export complete stored effort/group decisions for explicitly named cases."""
    cases = validate_labels(labels)
    result = {"format_version": FORMAT_VERSION, "dataset_id": labels["dataset_id"], "cases": []}
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN")
        for id_, label in sorted(cases.items()):
            activity = c.execute(
                "SELECT stream_hash,deleted_at FROM activities WHERE id=?", (label["activity_id"],)
            ).fetchone()
            require(
                activity is not None and activity["deleted_at"] is None,
                "Review activity missing or deleted",
            )
            row = {
                "id": id_,
                "kind": label["kind"],
                "activity_id": label["activity_id"],
                "stream_hash": activity["stream_hash"],
                "complete": True,
            }
            if label["kind"] == "segment":
                definition = c.execute(
                    "SELECT id FROM segment_versions WHERE id=?", (label["segment_version_id"],)
                ).fetchone()
                require(definition is not None, "Segment definition missing")
                row["segment_version_id"] = label["segment_version_id"]
                efforts = c.execute(
                    """WITH ranks AS (
                    SELECT e.id,ROW_NUMBER() OVER (ORDER BY e.elapsed_s,e.start,e.id) AS rank
                    FROM segment_efforts e JOIN activities a ON a.id=e.activity_id
                    WHERE e.segment_version_id=? AND a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0)
                    SELECT e.id,e.start,e.end,e.eligible,e.excluded,e.uncertainty_s,e.method_version,r.rank
                    FROM segment_efforts e LEFT JOIN ranks r ON r.id=e.id
                    WHERE e.segment_version_id=? AND e.activity_id=? ORDER BY e.start,e.id""",
                    (
                        label["segment_version_id"],
                        label["segment_version_id"],
                        label["activity_id"],
                    ),
                ).fetchall()
                row["method_versions"] = sorted({effort["method_version"] for effort in efforts})
                row["efforts"] = [
                    {
                        **{
                            key: effort[key]
                            for key in ("id", "start", "end", "uncertainty_s", "rank")
                        },
                        "eligible": bool(effort["eligible"]),
                        "excluded": bool(effort["excluded"]),
                    }
                    for effort in efforts
                ]
            else:
                reference = c.execute(
                    "SELECT stream_hash,deleted_at FROM activities WHERE id=?",
                    (label["reference_activity_id"],),
                ).fetchone()
                require(
                    reference is not None and reference["deleted_at"] is None,
                    "Route reference missing or deleted",
                )
                members = c.execute(
                    "SELECT activity_id,route_id,method_version FROM route_members WHERE activity_id IN (?,?)",
                    (label["activity_id"], label["reference_activity_id"]),
                ).fetchall()
                membership = {member["activity_id"]: member["route_id"] for member in members}
                row.update(
                    {
                        "reference_activity_id": label["reference_activity_id"],
                        "reference_stream_hash": reference["stream_hash"],
                        "method_versions": sorted({member["method_version"] for member in members}),
                        "same_route": (
                            membership[label["activity_id"]]
                            == membership[label["reference_activity_id"]]
                        )
                        if label["activity_id"] in membership
                        and label["reference_activity_id"] in membership
                        else None,
                    }
                )
            result["cases"].append(row)
        c.rollback()
    validate_results(labels, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    score = commands.add_parser("evaluate", help="Compare independent labels and complete results")
    score.add_argument("labels", type=Path)
    score.add_argument("results", type=Path)
    score.add_argument("--output", type=Path, required=True)
    export = commands.add_parser(
        "export", help="Read stored results from an explicit database copy"
    )
    export.add_argument("labels", type=Path)
    export.add_argument("--database", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        labels = json.loads(args.labels.read_text())
        result = (
            evaluate(labels, json.loads(args.results.read_text()))
            if args.command == "evaluate"
            else export_results(args.database, labels)
        )
        # Do not overwrite reviewed labels, prior results or existing reports.
        with args.output.open("x") as output:
            output.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"Evaluation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
