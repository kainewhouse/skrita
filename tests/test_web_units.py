"""Unit-preference helpers of the web UI, run under node (skipped when node is missing)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "skrita" / "static"
NODE = shutil.which("node")


def helpers() -> str:
    js = (STATIC / "app.js").read_text()
    return js.split("// units:begin", 1)[1].split("\n", 1)[1].split("// units:end", 1)[0]


def run(units: str | None, expression: str):
    prelude = (
        '"use strict";\n'
        f"const store = {json.dumps({} if units is None else {'skritaUnits': units})};\n"
        "const localStorage = {getItem: k => k in store ? store[k] : null};\n"
        "function number(value, digits = 1) { return value == null || Number.isNaN(value) ? '—' : "
        "value.toLocaleString('en-US', {maximumFractionDigits: digits}); }\n"
    )
    script = prelude + helpers() + f"\nconsole.log(JSON.stringify({expression}));"
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def test_web_units_ui_wiring():
    js = (STATIC / "app.js").read_text()
    html = (STATIC / "index.html").read_text()
    assert 'id="units"' in html and 'aria-label="Units"' in html
    assert "skritaUnits" in js and "renderDetail()" in js


@needs_node
@pytest.mark.parametrize("saved", [None, "imperial", "bogus", ""])
def test_imperial_is_the_default(saved):
    assert run(saved, "[distance(1609.344), elevation(304.8), speed(4.4704), pace(335.28)]") == [
        "1 mi",
        "1,000 ft",
        "10 mph",
        "9:00 /mi",
    ]


@needs_node
def test_metric_when_chosen():
    assert run("metric", "[distance(5000), elevation(120), speed(10), pace(300)]") == [
        "5 km",
        "120 m",
        "36 km/h",
        "5:00 /km",
    ]


@needs_node
@pytest.mark.parametrize("units", [None, "metric"])
def test_missing_values_show_a_dash(units):
    expression = (
        "[distance(null), distance(NaN), elevation(undefined), elevation(NaN),"
        " speed(null), pace(null), pace(NaN), targetName(null)]"
    )
    assert run(units, expression) == ["—"] * 8


@needs_node
def test_split_pace_follows_the_split_unit():
    assert run("imperial", 'pace(300, "metric")') == "5:00 /km"
    assert run("metric", 'pace(300, "imperial")') == "8:03 /mi"
    assert run("metric", 'distance(1609.344, 1, "imperial")') == "1 mi"


@needs_node
@pytest.mark.parametrize("units", [None, "metric"])
def test_named_distances_are_kept_in_both_systems(units):
    names = run(
        units,
        "[400, 1000, 5000, 10000, 1609.344, 1609, 8046.72, 21097.5, 42195].map(m => targetName(m))",
    )
    assert names == [
        "400 m",
        "1 km",
        "5 km",
        "10 km",
        "1 mi",
        "1 mi",
        "5 mi",
        "Half marathon",
        "Marathon",
    ]


@needs_node
def test_other_targets_are_converted():
    assert run(None, "targetName(3000.4)") == "1.864 mi"
    assert run("metric", "targetName(1500.5)") == "1.501 km"
