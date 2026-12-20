import pytest
from conftest import gpx_bytes, track

from skrita.metadata import ConflictError
from skrita.segment_editor import segment_geometry
from skrita.worker import Worker


def test_geometry_retains_requested_indices_and_creation_guards(library):
    library.submit(gpx_bytes(track()), "ride.gpx")
    Worker(library).drain()
    activity_id = library.list_activities()[0]["id"]
    geometry = segment_geometry(library, activity_id, 43, 127, max_points=10)
    assert len(geometry["points"]) <= 10
    assert {43, 127} <= {p["sample_index"] for p in geometry["points"]}
    assert geometry["points"][-1]["distance_m"] > 0
    with pytest.raises(ConflictError):
        library.create_segment(activity_id, 43, 127, "Hill", expected_stream_hash="stale")
    with pytest.raises(ConflictError):
        library.create_segment(activity_id, 43, 127, "Hill", expected_sport="running")
    segment = library.create_segment(
        activity_id,
        43,
        127,
        "Hill",
        expected_stream_hash=geometry["stream_hash"],
        expected_sport=geometry["sport"],
    )
    assert segment
    with pytest.raises(ValueError):
        segment_geometry(library, activity_id, 127, 43)


def test_geometry_breaks_on_gps_loss_and_timed_gaps():
    activity = track(coords=[(0, 0), (100, 0), (200, 0), (300, 0), (400, 0)])
    activity.samples[2].latitude = None
    activity.samples[4].time = activity.samples[3].time.replace(minute=1)

    class FakeLibrary:
        def activity(self, _):
            return {"stream_hash": "synthetic", "sport": "cycling"}, activity

    result = segment_geometry(FakeLibrary(), "synthetic")
    points = result["points"]
    assert points[0]["block"] == points[1]["block"]
    assert points[1]["block"] != points[3]["block"] != points[4]["block"]
    assert points[2]["distance_m"] is None
    assert points[1]["distance_m"] == points[3]["distance_m"] == points[4]["distance_m"]
