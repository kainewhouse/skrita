# Route and segment review

Roadmap item 12 and [SPEC Gate 3](handoff/SPEC.md#gate-3--trustworthy-personal-segments) require the owner's independently labeled recordings. The evaluator is ready; **no real route labels or real accuracy results have been collected**. Existing [matching tests](../tests/test_matching.py) and evaluator tests use synthetic data. They do not establish the real-data gate.

`scripts/evaluate_matching.py` compares manual labels with complete exported stored results. It neither opens GPS streams nor runs or changes the matcher. Its optional exporter opens an explicitly supplied SQLite database with `mode=ro`, reads one snapshot, and exports only the named cases. It does not connect to Garmin, read credentials, run jobs, or alter a library. Use a restored private backup copy after its jobs finish, so the label and result versions remain reproducible. Keep labels, snapshots and reports under an ignored private data directory; activity IDs and timestamps remain personal information even without coordinates.

## Human review boundary

The owner must select representative recordings and inspect the original tracks and chosen segment definitions. Include clean repeats, stops, noisy GPS, long gaps, parallel trails, reverse traversal, loops and multiple laps. Label every actual traversal in each selected activity/definition pair, including the fact that there are none for a definite negative. Identify which traversals are clean and safe for automatic ranking. Choose boundary timing tolerances independently of matcher output; real GPS uncertainty is not ground-truth timing precision.

Assign `tuning` and `holdout` recordings before adjusting tolerances. Keep related repeated recordings together when needed to avoid leaking the same error pattern across splits. Tune on the former, and evaluate the latter without further adjustment. The tool reports these splits separately; it cannot prove independence or representative sampling. Mark unresolved cases `uncertain` instead of guessing. These cases are counted, excluded from accuracy denominators, and prevent the holdout sample checks from passing.

No recording has been selected or labeled on the owner's behalf. The next human action is to choose a bounded private review set and supply judgments. This document adds no competing ordered roadmap.

## Labels format, version 1

Each JSON file has `format_version: 1`, a nonempty `dataset_id`, `data_kind: "synthetic"` or `"real"`, and a `cases` array. IDs must be unique. An empty set produces incomplete evidence. The following example is fictional and shows the segment shape:

```json
{
  "format_version": 1,
  "dataset_id": "fictional-review-example",
  "data_kind": "synthetic",
  "cases": [
    {
      "id": "fictional-clean-lap",
      "kind": "segment",
      "split": "holdout",
      "status": "reviewed",
      "activity_id": "fictional-activity",
      "stream_hash": "fictional-source-hash",
      "segment_version_id": 1,
      "scenarios": ["clean_repeat"],
      "expected": [
        {
          "id": "lap-1",
          "start": "2026-01-01T12:00:10+00:00",
          "end": "2026-01-01T12:00:20+00:00",
          "clean": true,
          "pr_eligible": true,
          "tolerance_s": 1
        }
      ]
    }
  ]
}
```

`stream_hash` pins the activity's canonical revision. `segment_version_id` is the positive integer primary key in `segment_versions`, **not** the segment UUID or its revision ordinal. Both are available in the stored library; retain them with the private review notes. An empty `expected` list means a reviewed negative only when `status` is `reviewed`. Offsets are mandatory on timestamps, and end must follow start. Each boundary must fall within the label's nonnegative `tolerance_s`; the value is not an interval-overlap percentage. `clean` and `pr_eligible` are independent explicit boolean judgments.

Allowed `scenarios`: `clean_repeat`, `stops`, `noisy_gps`, `long_gap`, `parallel`, `reverse`, `loop`, `multiple_laps`. Multiple tags may describe one case. A tag records the reviewer's judgment; the evaluator cannot verify it from geometry.

A route case shares `id`, `kind: "route"`, `split`, `status`, `activity_id`, `stream_hash` and `scenarios`, then adds `reference_activity_id`, `reference_stream_hash` and the manual boolean `same_route` (`null` is allowed when status is `uncertain`). It has no expected traversal list. The exporter compares stored route-group membership, not a fresh all-pairs geometry test. A missing group is exported as `same_route: null` and reported as unclassified. The current grouping's start-point and import-order limitations still apply; see [ALGORITHMS](ALGORITHMS.md#whole-routes).

## Results and commands

Create independent labels first. Export only an explicitly chosen private copy:

```sh
.venv/bin/python scripts/evaluate_matching.py export \
  data/matching-review/labels.json \
  --database data/matching-review/library-copy/library.sqlite3 \
  --output data/matching-review/results-v1.json

.venv/bin/python scripts/evaluate_matching.py evaluate \
  data/matching-review/labels.json data/matching-review/results-v1.json \
  --output data/matching-review/report-v1.json
```

The output parent directory must already exist, and output files must be new. The script refuses overwrite. Inputs with missing/extra/duplicate cases, stale stream pins, incomplete results, invalid intervals or missing ranks fail with exit code 2. A successfully written report returns 0 even when its accuracy checks fail: inspect `gate3_sample_checks.status`, not process exit status.

Results have the same `format_version`, `dataset_id` and case identities/provenance. Each case contains `complete: true` and `method_versions`, preserving the stored matcher versions (empty when no result rows carry them). A segment case has `efforts`, each containing `id`, `start`, `end`, boolean `eligible`/`excluded`, nonnegative `uncertainty_s`, and `rank` (positive integer or `null`). Rank is against **all** eligible, non-excluded, non-deleted stored efforts for that exact definition, ordered by elapsed time, start and ID. It is not a rank recomputed inside the labeled subset. The exporter includes excluded and review-only efforts, without promoting them into ranks. Route cases contain boolean/null `same_route`.

The exporter does not establish that processing is complete, that all rows use the intended current method version, or that old segment definitions are still the active ones. Check queue state and stored versions before freezing a review copy. Reparse, metadata edits or changed definitions require updated provenance and a fresh review; never relabel a failed case just to improve the score.

## Report interpretation

The report gives separate segment and route statistics for each split, plus per-case matches and misses. Expected and actual segment intervals receive a maximum one-to-one assignment when both boundary errors fit the independently chosen tolerance. Deterministic augmenting paths prevent a greedy pairing from losing a valid lap. One expected lap cannot explain duplicate actual efforts.

- Segment precision/recall count all detected traversals, including review-only and excluded results. Clean recall uses only manually clean expected traversals. Clean **eligible** recall separately asks whether clean, manually PR-eligible traversals were detected as eligible and non-excluded.
- Lap-count failures compare all actual and expected traversals per fully reviewed pair. False eligible results are eligible/non-excluded detections with no compatible manual traversal, or with a manual `pr_eligible: false` judgment. False PRs are such results at rank 1, or any rank-1 result marked excluded/review-only.
- Signed start/end error, absolute elapsed-time error and reported uncertainty remain separate. Matcher uncertainty never expands manual tolerance. Whether elapsed error fits reported uncertainty is descriptive; reported bracketing-time uncertainty does not measure positional GPS error.
- Routes have pair-level false positives, false negatives, precision/recall and unclassified counts. These do not substitute for traversal-level segment metrics.

Holdout sample checks fail for any false PR, unsafe eligible effort, lap-count failure, or clean/clean-eligible recall below 95%. They are incomplete without clean/clean-eligible examples, rank-1 examples, all eight reviewed segment scenario tags, or with unresolved holdout labels. Otherwise the status is `thresholds_pass`, meaning only that **this labeled sample** met those checks. Empty denominators remain `null` rather than 100%.

`real_data_gate_established` is always `false`, and `requires_owner_review` is always `true`. The tool cannot authenticate labels, prove holdout independence, validate sample coverage, establish real timing truth, or demonstrate the whole end-to-end Gate 3 requirements. Small sample rates have no confidence guarantee. The owner must review the result and remaining operational checks before treating real matching as trustworthy. Synthetic success never establishes real-data accuracy.
