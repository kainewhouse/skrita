"""Independent synthetic labels and bounded matching-evaluation safety checks."""

import copy
import json
import runpy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import gpx_bytes

from skrita.worker import Worker

_script = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/evaluate_matching.py"))
SCENARIOS = _script["SCENARIOS"]
evaluate, export_results, main, pair_intervals = (
    _script[name] for name in ("evaluate", "export_results", "main", "pair_intervals")
)


def timestamp(seconds):
    return (datetime(2026, 1, 1, 12, tzinfo=UTC) + timedelta(seconds=seconds)).isoformat()


def expected(id_="lap", start=10, end=20, **overrides):
    return {
        "id": id_,
        "start": timestamp(start),
        "end": timestamp(end),
        "clean": True,
        "pr_eligible": True,
        "tolerance_s": 1,
        **overrides,
    }


def effort(id_="effort", start=10, end=20, **overrides):
    return {
        "id": id_,
        "start": timestamp(start),
        "end": timestamp(end),
        "eligible": True,
        "excluded": False,
        "uncertainty_s": 2,
        "rank": 1,
        **overrides,
    }


def documents():
    case = {
        "id": "synthetic",
        "kind": "segment",
        "split": "holdout",
        "status": "reviewed",
        "activity_id": "synthetic-activity",
        "stream_hash": "a" * 64,
        "segment_version_id": 1,
        "scenarios": sorted(SCENARIOS),
        "expected": [expected()],
    }
    labels = {
        "format_version": 1,
        "dataset_id": "synthetic-only",
        "data_kind": "synthetic",
        "cases": [case],
    }
    result = {
        key: case[key] for key in ("id", "kind", "activity_id", "stream_hash", "segment_version_id")
    }
    result.update({"complete": True, "method_versions": ["1.3.0"], "efforts": [effort()]})
    return labels, {"format_version": 1, "dataset_id": labels["dataset_id"], "cases": [result]}


def test_perfect_bounded_sample_never_establishes_real_gate():
    labels, results = documents()
    report = evaluate(labels, results)
    holdout = report["splits"]["holdout"]["segments"]
    assert holdout["precision"] == holdout["clean_eligible_recall"] == 1
    assert holdout["false_prs"] == holdout["lap_count_failures"] == 0
    assert report["gate3_sample_checks"]["status"] == "thresholds_pass"
    assert report["real_data_gate_established"] is False
    assert report["gate3_sample_checks"]["requires_owner_review"] is True
    assert report["splits"]["tuning"]["segments"]["recall"] is None


def test_duplicates_are_false_positives_and_cannot_share_one_label():
    labels, results = documents()
    results["cases"][0]["efforts"].append(effort("duplicate", rank=2))
    metrics = evaluate(labels, results)["splits"]["holdout"]["segments"]
    assert metrics["true_positive"] == 1 and metrics["false_positive"] == 1
    assert metrics["lap_count_failures"] == 1 and metrics["false_eligible"] == 1


def test_large_reported_uncertainty_does_not_relax_manual_tolerance():
    labels, results = documents()
    results["cases"][0]["efforts"] = [effort(start=12, end=22, uncertainty_s=1000)]
    report = evaluate(labels, results)
    metrics = report["splits"]["holdout"]["segments"]
    assert metrics["false_prs"] == 1 and metrics["clean_recall"] == 0
    assert report["gate3_sample_checks"]["status"] == "fail"


def test_review_only_detection_is_separate_from_eligible_recall_and_timing():
    labels, results = documents()
    results["cases"][0]["efforts"] = [effort(end=21, eligible=False, rank=None, uncertainty_s=0.5)]
    report = evaluate(labels, results)
    metrics = report["splits"]["holdout"]["segments"]
    assert metrics["clean_recall"] == 1 and metrics["clean_eligible_recall"] == 0
    assert metrics["review_only_detected"] == 1 and metrics["false_prs"] == 0
    timing = report["cases"][0]["matched"][0]
    assert timing["absolute_elapsed_error_s"] == 1
    assert timing["elapsed_error_within_reported_uncertainty"] is False
    labels["cases"][0]["expected"][0]["pr_eligible"] = False
    results["cases"][0]["efforts"] = [effort()]
    assert evaluate(labels, results)["splits"]["holdout"]["segments"]["false_prs"] == 1


def test_maximum_assignment_avoids_greedy_lap_loss():
    labels = [expected("a", tolerance_s=2), expected("b", start=9, end=19, tolerance_s=0)]
    actual = [effort("first", start=9, end=19), effort("second", start=12, end=22)]
    assert pair_intervals(labels, actual) == {0: 1, 1: 0}


def test_tuning_uncertain_and_missing_scenarios_do_not_become_holdout_success():
    labels, results = documents()
    labels["cases"][0]["split"] = "tuning"
    report = evaluate(labels, results)
    assert report["splits"]["tuning"]["segments"]["recall"] == 1
    assert report["gate3_sample_checks"]["status"] == "incomplete"
    labels["cases"][0]["split"] = "holdout"
    labels["cases"][0]["status"] = "uncertain"
    report = evaluate(labels, results)
    assert report["splits"]["holdout"]["uncertain_cases"] == 1
    assert report["splits"]["holdout"]["segments"]["expected"] == 0
    assert "unresolved_holdout_labels" in report["gate3_sample_checks"]["missing_evidence"]


def test_route_confusion_and_unclassified_are_separate_from_segment_metrics():
    labels, results = documents()
    label = labels["cases"][0]
    label.update(
        {
            "kind": "route",
            "reference_activity_id": "reference",
            "reference_stream_hash": "b" * 64,
            "same_route": False,
        }
    )
    result = results["cases"][0]
    result.update(
        {
            "kind": "route",
            "reference_activity_id": "reference",
            "reference_stream_hash": "b" * 64,
            "same_route": True,
        }
    )
    routes = evaluate(labels, results)["splits"]["holdout"]["routes"]
    assert routes["false_positive"] == 1 and routes["precision"] == 0
    result["same_route"] = None
    routes = evaluate(labels, results)["splits"]["holdout"]["routes"]
    assert routes["unclassified"] == 1 and routes["correct"] == 0


@pytest.mark.parametrize(
    "change", ["stream", "partial", "missing", "duplicate", "naive", "negative", "rank"]
)
def test_rejects_stale_partial_ambiguous_or_invalid_inputs(change):
    labels, results = documents()
    row = results["cases"][0]
    if change == "stream":
        row["stream_hash"] = "changed"
    elif change == "partial":
        row["complete"] = False
    elif change == "missing":
        results["cases"] = []
    elif change == "duplicate":
        row["efforts"].append(copy.deepcopy(row["efforts"][0]))
    elif change == "naive":
        labels["cases"][0]["expected"][0]["start"] = "2026-01-01T12:00:10"
    elif change == "negative":
        row["efforts"][0]["uncertainty_s"] = -1
    else:
        row["efforts"][0].pop("rank")
    with pytest.raises(ValueError):
        evaluate(labels, results)


def test_sqlite_export_is_complete_readonly_and_keeps_eligibility(library, monkeypatch):
    library.submit(gpx_bytes(), "synthetic.gpx")
    Worker(library).drain()
    activity_id = library.list_activities()[0]["id"]
    library.create_segment(activity_id, 50, 250, "Synthetic review")
    Worker(library).drain()
    with library.db.connect() as c:
        version = c.execute("SELECT id FROM segment_versions").fetchone()[0]
        stream = c.execute(
            "SELECT stream_hash FROM activities WHERE id=?", (activity_id,)
        ).fetchone()[0]
        before = c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0]
    labels, _ = documents()
    labels["cases"][0].update(
        {
            "activity_id": activity_id,
            "stream_hash": stream,
            "segment_version_id": version,
            "expected": [expected(start=50, end=250)],
        }
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Exporter must not open GPS streams")

    monkeypatch.setattr(library.archive, "read_activity", forbidden)
    exported = export_results(library.settings.db_path, labels)
    assert exported["cases"][0]["efforts"][0]["eligible"] is True
    assert exported["cases"][0]["efforts"][0]["rank"] == 1
    assert evaluate(labels, exported)["splits"]["holdout"]["segments"]["recall"] == 1
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == before
    labels["cases"][0]["stream_hash"] = "stale"
    with pytest.raises(ValueError, match="provenance"):
        export_results(library.settings.db_path, labels)


def test_cli_writes_new_reports_and_refuses_overwrite(tmp_path):
    labels, results = documents()
    label_file, result_file, output = (
        tmp_path / name for name in ("labels.json", "results.json", "report.json")
    )
    label_file.write_text(json.dumps(labels))
    result_file.write_text(json.dumps(results))
    assert main(["evaluate", str(label_file), str(result_file), "--output", str(output)]) == 0
    assert json.loads(output.read_text())["dataset_id"] == "synthetic-only"
    with pytest.raises(SystemExit) as error:
        main(["evaluate", str(label_file), str(result_file), "--output", str(output)])
    assert error.value.code == 2
