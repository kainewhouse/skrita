"""Track continuity rule of the web map, run under node (skipped when node is missing)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

APP_JS = Path(__file__).resolve().parents[1] / "src" / "skrita" / "static" / "app.js"
NODE = shutil.which("node")


def gaps(rows) -> list[bool]:
    points = [
        {"elapsed_s": t, "latitude": 40 + step * 1e-4, "longitude": -105.0, "block": block}
        for t, step, block in rows
    ]
    helpers = APP_JS.read_text().split("// track:begin", 1)[1].split("\n", 1)[1]
    helpers = helpers.split("// track:end", 1)[0]
    script = (
        f"{helpers}\nconst p = {json.dumps(points)}, limit = trackGapLimit(p);"
        "console.log(JSON.stringify(p.slice(1).map((b, i) => trackGap(p[i], b, limit))));"
    )
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_only_real_recording_gaps_break_the_track():
    sensor_changes = [(0, 0, 1), (5, 1, 2), (10, 2, 3)]
    assert gaps(sensor_changes) == [False, False]
    recording_gap = [(0, 0, 1), (5, 1, 1), (305, 40, 1), (310, 41, 1)]
    assert gaps(recording_gap) == [False, True, False]
    pause_in_place = [(0, 0, 1), (5, 1, 1), (305, 2, 2), (310, 3, 2)]
    assert gaps(pause_in_place) == [False, False, False]
    thinned = [(0, 0, 1), (40, 20, 1), (80, 40, 1), (120, 60, 1)]
    assert gaps(thinned) == [False, False, False]
    untimed = [(None, 0, 1), (None, 1, 1), (None, 2, 2)]
    assert gaps(untimed) == [False, True]
