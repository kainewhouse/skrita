"""Activity search, keyset pagination and current-library PR counts (synthetic rows only)."""

import json

import pytest
from fastapi.testclient import TestClient

from skrita.activity_search import decode_cursor, encode_cursor
from skrita.api import create_app
from skrita.config import Settings

ANALYSIS = {"version": "test", "metrics": {}, "warnings": [], "splits": {"km": []}}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(tmp_path / "library"))
    app.state.db = app.state.library.db
    with TestClient(app) as test_client:
        yield test_client


def add_activity(c, id_, start, *, name=None, sport="cycling", deleted=False):
    # No archives exist: list queries must be answerable from stored rows only.
    c.execute(
        "INSERT INTO imports(hash,original_path,format,byte_count,created_at) VALUES (?,?,?,?,?)",
        (id_, "missing-original", "gpx", 1, "2026-01-01T00:00:00+00:00"),
    )
    c.execute(
        """INSERT INTO activities(id,import_hash,session_index,name,sport,start,end,
        stream_path,stream_hash,parser_version,created_at,deleted_at,analysis_json)
        VALUES (?,?,0,?,?,?,?,?,?,?,?,?,?)""",
        (
            id_,
            id_,
            name or f"Synthetic {id_}",
            sport,
            start,
            None,
            "missing-stream",
            "test-hash",
            "test",
            "2026-01-01T00:00:00+00:00",
            "2026-01-01T00:00:00+00:00" if deleted else None,
            json.dumps(ANALYSIS),
        ),
    )


def add_best(c, id_, activity, *, kind="distance", target=1000, value=100, start=None, **flags):
    c.execute(
        "INSERT INTO best_efforts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            id_,
            activity,
            kind,
            target,
            value,
            start or "2026-01-01T12:00:00+00:00",
            "2026-01-01T13:00:00+00:00",
            flags.get("eligible", 1),
            flags.get("excluded", 0),
            "synthetic",
            "test-analysis",
        ),
    )


def day(n, hour=12):
    return f"2026-01-{n:02d}T{hour:02d}:00:00+00:00"


def counts(items):
    return {item["id"]: item["pr_count"] for item in items}


def test_pr_count_matches_records_ordering(client):
    db = client.app.state.db
    with db.transaction() as c:
        for id_, start in (("a", day(1)), ("b", day(2)), ("c", day(3)), ("run", day(4))):
            add_activity(c, id_, start, sport="running" if id_ == "run" else "cycling")
        add_activity(c, "gone", day(5), deleted=True)
        # 1 km: a and b tie on value; the earlier effort start wins, as in /api/records.
        add_best(c, "a1", "a", value=100, start=day(1))
        add_best(c, "b1", "b", value=100, start=day(2))
        add_best(c, "c1", "c", value=99, start=day(3), excluded=1)
        # The deleted activity's faster effort does not count.
        add_best(c, "g1", "gone", value=50)
        # Power ranks descending; ineligible efforts never count.
        add_best(c, "a2", "a", kind="power", target=60, value=250)
        add_best(c, "b2", "b", kind="power", target=60, value=300)
        add_best(c, "c2", "c", kind="power", target=60, value=400, eligible=0)
        # Sports are separate: a slower running effort is still the running record.
        add_best(c, "r1", "run", value=300)
        add_best(c, "c3", "c", target=5000, value=600)
    listed = client.get("/api/activities").json()
    assert isinstance(listed, list)
    assert counts(listed) == {"a": 1, "b": 1, "c": 1, "run": 1}
    records = client.get("/api/records").json()
    expected = {}
    for record in records:
        expected[record["activity_id"]] = expected.get(record["activity_id"], 0) + 1
    assert counts(listed) == {k: expected.get(k, 0) for k in counts(listed)}
    searched = client.get("/api/activities/search").json()
    assert searched["pr_count_basis"] == "current_library"
    assert counts(searched["items"]) == counts(listed)
    # Excluding the current 1 km record hands it to the next effort immediately.
    client.patch(
        "/api/efforts/record/a1", json={"excluded": True}, headers={"X-Skrita-Client": "local"}
    )
    assert counts(client.get("/api/activities").json())["b"] == 2
    assert counts(client.get("/api/activities").json())["a"] == 0


def test_legacy_list_shape_and_offset_paging_unchanged(client):
    db = client.app.state.db
    with db.transaction() as c:
        for n in range(1, 6):
            add_activity(c, f"id{n}", day(n), sport="running" if n % 2 else "cycling")
    first = client.get("/api/activities?limit=2").json()
    second = client.get("/api/activities?limit=2&offset=2").json()
    assert [a["id"] for a in first + second] == ["id5", "id4", "id3", "id2"]
    assert set(first[0]) == {
        "id",
        "name",
        "sport",
        "start",
        "end",
        "analysis",
        "analysis_version",
        "pr_count",
        "photo_count",
        "cover_photo_id",
        "display_sport",
        "automatic_title",
        "name_overridden",
    }
    assert "splits" not in first[0]["analysis"]
    assert [a["id"] for a in client.get("/api/activities?sport=cycling").json()] == ["id4", "id2"]
    assert "activity_search" in client.get("/api/capabilities").json()["features"]


def test_keyset_pagination_is_complete_and_stable(client):
    db = client.app.state.db
    with db.transaction() as c:
        # Equal starts tie-break on ID; unknown starts come last.
        for id_, start in (("b", day(2)), ("a", day(2)), ("c", day(1)), ("z", None), ("y", None)):
            add_activity(c, id_, start)
        add_activity(c, "x", day(3), deleted=True)
    seen, cursor, totals = [], None, set()
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/activities/search", params=params).json()
        totals.add(page["total"])
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        assert page["order"] == "start_desc_id_asc"
        if cursor is None:
            break
        if len(seen) == 2:
            # A newer import between pages must not duplicate or skip older rows.
            with db.transaction() as c:
                add_activity(c, "new", day(9))
    assert seen == ["a", "b", "c", "y", "z"]
    assert totals == {5, 6}
    legacy = [a["id"] for a in client.get("/api/activities?limit=100").json()]
    assert legacy == ["new", "a", "b", "c", "y", "z"]
    assert client.get("/api/activities/search").json()["sports"] == [
        {"sport": "cycling", "count": 6}
    ]


def test_keyword_sport_and_date_filters(client):
    db = client.app.state.db
    with db.transaction() as c:
        add_activity(c, "1", "2026-03-01T06:30:00+00:00", name="Morning Trail Run", sport="running")
        add_activity(c, "2", "2026-03-01T07:30:00+00:00", name="Evening trail ride")
        add_activity(c, "3", "2026-03-02T06:59:59+00:00", name="100% effort_day")
        add_activity(c, "4", "2026-03-02T07:00:00+00:00", name="1000 effort day", sport="running")
        add_activity(c, "5", None, name="Undated trail")

    def ids(**params):
        page = client.get("/api/activities/search", params=params)
        assert page.status_code == 200, page.text
        return [item["id"] for item in page.json()["items"]]

    assert ids(q="TRAIL") == ["2", "1", "5"]
    assert ids(q="  trail   run ") == ["1"]
    assert ids(q="trail", sport="cycling") == ["2", "5"]
    assert ids(q="trail", sport="running") == ["1"]
    # LIKE wildcards are literal characters.
    assert ids(q="100%") == ["3"]
    assert ids(q="effort_") == ["3"]
    assert ids(q="") == ["4", "3", "2", "1", "5"]
    # Denver is UTC-7 in March: 1 March local is [07:00Z 1 March, 07:00Z 2 March).
    denver = {"timezone": "America/Denver"}
    assert ids(start_from="2026-03-01", start_to="2026-03-01", **denver) == ["3", "2"]
    assert ids(start_from="2026-03-02", **denver) == ["4"]
    assert ids(start_to="2026-02-28", **denver) == ["1"]
    assert ids(start_from="2026-03-01", start_to="2026-03-01") == ["2", "1"]
    page = client.get("/api/activities/search", params={"sport": "running", "limit": 1}).json()
    assert page["total"] == 2 and page["next_cursor"]


@pytest.mark.parametrize(
    "params",
    [
        {"start_from": "2026-03-02", "start_to": "2026-03-01"},
        {"start_from": "2026-03-01", "timezone": "Mars/Olympus"},
        {"start_from": "yesterday"},
        {"cursor": "not-a-cursor"},
        {"cursor": "v1.bm90IGpzb24"},
        {"limit": 0},
        {"limit": 201},
        {"q": "x" * 201},
        {"q": "a b c d e f g h i"},
    ],
)
def test_invalid_search_parameters(client, params):
    assert client.get("/api/activities/search", params=params).status_code == 422


def test_cursor_round_trip():
    assert decode_cursor(encode_cursor("2026-01-01T00:00:00+00:00", "abc")) == (
        "2026-01-01T00:00:00+00:00",
        "abc",
    )
    assert decode_cursor(encode_cursor(None, "abc")) == (None, "abc")
    with pytest.raises(ValueError):
        decode_cursor("v1." + encode_cursor(None, "x")[3:] + "!!")


def test_pr_counts_equal_records_on_random_synthetic_library(client):
    import random

    rng = random.Random(8)
    db = client.app.state.db
    with db.transaction() as c:
        for n in range(60):
            sport = rng.choice(["running", "cycling", "hiking"])
            add_activity(c, f"r{n:02d}", day(1 + n % 28, n % 24), sport=sport, deleted=n % 13 == 0)
            for kind, target in (("distance", 1000), ("distance", 5000), ("power", 60)):
                if rng.random() < 0.8:
                    add_best(
                        c,
                        f"r{n:02d}-{kind}-{target}",
                        f"r{n:02d}",
                        kind=kind,
                        target=target,
                        # Few distinct values force ties broken by start then ID.
                        value=rng.choice([90, 100, 110]) * (3 if sport == "running" else 1),
                        start=day(1 + n % 5),
                        excluded=int(rng.random() < 0.1),
                        eligible=int(rng.random() < 0.9),
                    )
    expected = {}
    for record in client.get("/api/records").json():
        expected[record["activity_id"]] = expected.get(record["activity_id"], 0) + 1
    listed = client.get("/api/activities?limit=1000").json()
    assert {a["id"]: a["pr_count"] for a in listed if a["pr_count"]} == expected
    paged, cursor = {}, None
    while True:
        params = {"limit": 7, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/activities/search", params=params).json()
        paged.update({a["id"]: a["pr_count"] for a in page["items"]})
        if not (cursor := page["next_cursor"]):
            break
    assert {k: v for k, v in paged.items() if v} == expected
    assert len(paged) == len(listed) == page["total"]


def test_backcountry_display_sport_uses_garmin_summary_and_effective_sport(client):
    db = client.app.state.db
    with db.transaction() as c:
        for identifier, sport, kind in [
            ("tour", "alpine_skiing", "backcountry_skiing"),
            ("resort", "alpine_skiing", "resort_skiing"),
            ("changed", "running", "backcountry_skiing"),
        ]:
            add_activity(c, identifier, day(1), sport=sport)
            c.execute(
                "INSERT INTO sources VALUES (?,?,?,?,?)",
                ("garmin", "personal", identifier, identifier, day(1)),
            )
            c.execute(
                "INSERT INTO provider_summaries VALUES (?,?,?,?,?)",
                (
                    "garmin",
                    "personal",
                    identifier,
                    json.dumps({"activityType": {"typeKey": kind}}),
                    day(1),
                ),
            )
    for endpoint in ("/api/activities", "/api/activities/search"):
        response = client.get(endpoint).json()
        rows = response if isinstance(response, list) else response["items"]
        values = {row["id"]: (row["sport"], row["display_sport"]) for row in rows}
        assert values == {
            "tour": ("alpine_skiing", "backcountry_skiing"),
            "resort": ("alpine_skiing", "resort_skiing"),
            "changed": ("running", None),
        }

    for selected, expected in (
        ("alpine_skiing", {"tour", "resort"}),
        ("backcountry_skiing", {"tour"}),
        ("resort_skiing", {"resort"}),
    ):
        page = client.get("/api/activities/search", params={"sport": selected}).json()
        assert {row["id"] for row in page["items"]} == expected
        assert page["total"] == len(expected)
        assert {s["sport"]: s["count"] for s in page["sports"]}[selected] == len(expected)


def test_automatic_fit_title_and_search_preserve_names(client):
    with client.app.state.db.transaction() as c:
        for key in ("tour", "renamed", "gpx"):
            add_activity(c, key, day(1), name="alpine_skiing activity", sport="alpine_skiing")
            if key != "gpx":
                c.execute("UPDATE imports SET format='fit' WHERE hash=?", (key,))
            c.execute("INSERT INTO sources VALUES ('garmin','personal',?,?,?)", (key, key, day(1)))
            c.execute(
                "INSERT INTO provider_summaries VALUES ('garmin','personal',?,?,?)",
                (key, json.dumps({"activityType": {"typeKey": "backcountry_skiing"}}), day(1)),
            )
        c.execute(
            "INSERT INTO activity_overrides(activity_id,name,updated_at) VALUES (?,?,?)",
            ("renamed", "alpine_skiing activity", day(1)),
        )
    items = {r["id"]: r for r in client.get("/api/activities").json()}
    assert all(r["name"] == "alpine_skiing activity" for r in items.values())
    assert items["tour"]["automatic_title"] == "Backcountry Skiing"
    assert items["tour"]["name_overridden"] is False
    assert items["renamed"]["name_overridden"] is True
    assert items["gpx"]["automatic_title"] is None
    for q, ids in [("country ski", {"tour"}), ("alpine", {"gpx", "renamed"})]:
        page = client.get("/api/activities/search", params={"q": q}).json()
        assert page["total"] == len(ids)
        assert {r["id"] for r in page["items"]} == ids
