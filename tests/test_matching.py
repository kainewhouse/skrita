from datetime import timedelta

import pytest
from conftest import track

from skrita.analysis import location
from skrita.matching import match_segment, route_geometry, same_route


def test_repeated_route_and_reverse():
    activity = track()
    points = route_geometry(activity)
    assert same_route(points, points)
    assert not same_route(points, list(reversed(points)))
    parallel = route_geometry(track([(i * 5, 60) for i in range(301)]))
    assert not same_route(points, parallel)


def test_segment_crossings_interpolate_and_count_stops():
    activity = track()
    reference = [location(p) for p in activity.samples[40:121]]
    matches = match_segment(activity, reference)
    assert len(matches) == 1
    assert matches[0].elapsed_s == pytest.approx(80)
    assert matches[0].eligible
    for sample in activity.samples[81:]:
        sample.time += timedelta(seconds=10)
    matches = match_segment(activity, reference)
    assert matches[0].elapsed_s == pytest.approx(90)


def test_rejects_shortcut_with_identical_endpoints():
    curved = track(
        [(i * 5, 0) for i in range(21)]
        + [(100, i * 5) for i in range(1, 21)]
        + [(100 + i * 5, 100) for i in range(1, 21)]
    )
    shortcut = track([(i * 5, i * 2.5) for i in range(41)])
    reference = [location(p) for p in curved.samples]
    assert match_segment(shortcut, reference) == []


def test_two_laps_and_wrong_direction():
    square = (
        [(i * 5, 0) for i in range(21)]
        + [(100, i * 5) for i in range(1, 21)]
        + [(100 - i * 5, 100) for i in range(1, 21)]
        + [(0, 100 - i * 5) for i in range(1, 21)]
    )
    activity = track(square + square[1:])
    reference = [location(p) for p in track(square).samples]
    matches = match_segment(activity, reference)
    assert len(matches) == 2
    assert [m.elapsed_s for m in matches] == pytest.approx([80, 80])
    assert match_segment(track(list(reversed(square))), reference) == []


def test_gaps_and_sparse_timing_cannot_award_pr():
    activity = track(step_s=20)
    reference = [location(p) for p in activity.samples[40:121]]
    matches = match_segment(activity, reference)
    assert matches and not matches[0].eligible
    activity.samples[70].part = 1
    assert match_segment(activity, reference) == []


def test_partial_recordings_near_endpoints_are_not_complete_efforts():
    activity = track()
    reference = [location(p) for p in activity.samples[40:121]]
    late_start = activity.model_copy(deep=True)
    late_start.samples = late_start.samples[42:]
    assert match_segment(late_start, reference) == []
    early_finish = activity.model_copy(deep=True)
    early_finish.samples = early_finish.samples[:119]
    assert match_segment(early_finish, reference) == []


def test_offset_crossing_samples_have_interpolated_timing():
    reference_activity = track()
    reference = [location(p) for p in reference_activity.samples[40:121]]
    offset = track([(i * 5 + 2, 0) for i in range(301)])
    (match,) = match_segment(offset, reference)
    assert match.elapsed_s == pytest.approx(80, abs=0.001)
    assert (match.start - offset.start).total_seconds() == pytest.approx(39.6, abs=0.001)


def test_resample_tolerates_floating_point_endpoint():
    from skrita.geo import resample

    # distance * i / i exceeds distance by one ulp for this length and spacing.
    points = [(40.0, -105.0), (40.0, -105.0006)]
    result = resample(points, 7)
    assert result[-1] == pytest.approx(points[-1])
