import json
from datetime import timedelta

import pytest
from conftest import fit_bytes, gpx_bytes, track

import skrita.library as library_module
from skrita.backup import backup_library, restore_library, verify_backup
from skrita.config import Settings
from skrita.diagnostics import inspect_library
from skrita.library import Library
from skrita.metadata import ConflictError, MetadataPatch
from skrita.worker import Worker


def ingest(library, activity=None):
    submitted = library.submit(gpx_bytes(activity), "activity.gpx")
    Worker(library).drain()
    return submitted["import_hash"], library.list_activities()[0]["id"]


def test_sport_override_preserves_source_and_invalidates_all_derived_data(library):
    hash_, id_ = ingest(library)
    original_row, source = library.activity(id_)
    library.create_segment(id_, 40, 120, "Cycling segment")
    Worker(library).drain()
    changed = library.update_metadata(
        id_, MetadataPatch(expected_revision=0, sport="running", name="My run")
    )
    assert changed["revision"] == 1
    assert library.records() == []
    assert library.list_activities()[0]["analysis"] is None
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM route_members").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == 0
    Worker(library).drain()
    assert {r["sport"] for r in library.records()} == {"running"}
    row, unchanged = library.activity(id_)
    assert unchanged == source
    assert row["stream_hash"] == original_row["stream_hash"]
    assert json.loads(row["analysis_input_json"])["metadata_revision"] == 1
    with library.db.connect() as c:
        assert (
            c.execute(
                "SELECT r.sport FROM routes r JOIN route_members m ON m.route_id=r.id"
            ).fetchone()[0]
            == "running"
        )
    # Existing segment definitions keep their sport. New definitions use the effective category.
    segment = library.create_segment(id_, 45, 125, "Running segment")
    Worker(library).drain()
    with library.db.connect() as c:
        assert (
            c.execute("SELECT sport FROM segments WHERE id=?", (segment["id"],)).fetchone()[0]
            == "running"
        )
    library.reparse(hash_)
    Worker(library).drain()
    assert library.metadata(id_)["effective"] == {"name": "My run", "sport": "running"}
    assert library.activity(id_)[1] == source


def test_clear_override_audit_conflicts_and_noops(library):
    _, id_ = ingest(library, track(sport="other"))
    assert library.records() == []
    library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="cycling"))
    Worker(library).drain()
    assert library.records()
    with pytest.raises(ConflictError):
        library.update_metadata(id_, MetadataPatch(expected_revision=0, name="Old edit"))
    assert not library.update_metadata(id_, MetadataPatch(expected_revision=1, sport="cycling"))[
        "changed"
    ]
    with pytest.raises(ValueError, match="at least"):
        library.update_metadata(id_, MetadataPatch(expected_revision=1))
    library.update_metadata(id_, MetadataPatch(expected_revision=1, sport=None))
    Worker(library).drain()
    assert library.metadata(id_)["effective"]["sport"] == "other"
    assert library.records() == []
    history = library.history(id_)
    assert [e["revision"] for e in history["metadata_edits"]] == [1, 2]
    assert history["metadata_edits"][-1]["overrides"]["sport"] is None
    with pytest.raises(ValueError):
        MetadataPatch(expected_revision=2, sport="cyling")
    with pytest.raises(ValueError):
        MetadataPatch(expected_revision=2, name="   ")


def test_stale_analysis_cannot_publish_after_metadata_change(library, monkeypatch):
    _, id_ = ingest(library)
    analyze = library_module.analyze

    def edit_during_analysis(activity):
        library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="running"))
        return analyze(activity)

    monkeypatch.setattr(library_module, "analyze", edit_during_analysis)
    library.analyze_activity(id_)
    assert library.activity(id_)[0]["analysis_json"] is None
    assert library.records() == []
    monkeypatch.setattr(library_module, "analyze", analyze)
    Worker(library).drain()
    assert {r["sport"] for r in library.records()} == {"running"}


def test_reviews_and_tombstones_survive_override_reparse_and_backup(library, tmp_path):
    hash_, id_ = ingest(library)
    best = library.records()[0]
    library.set_excluded("record", best["id"], True)
    library.update_metadata(id_, MetadataPatch(expected_revision=0, name="Keep me"))
    library.reparse(hash_)
    Worker(library).drain()
    assert best["id"] not in {r["id"] for r in library.records()}
    assert library.delete_activity(id_)
    library.reparse(hash_)
    Worker(library).drain()
    assert library.list_activities() == []
    with pytest.raises(KeyError):
        library.update_metadata(id_, MetadataPatch(expected_revision=1, name="Resurrect"))
    assert len(library.history(id_)["metadata_edits"]) == 1
    destination = tmp_path / "backup"
    backup_library(library, destination)
    restore_library(destination, tmp_path / "restored")
    restored = Library(Settings(tmp_path / "restored"))
    assert restored.restore_activity(id_)
    Worker(restored).drain()
    assert restored.metadata(id_)["effective"]["name"] == "Keep me"
    assert restored.history(id_) == library.history(id_)
    assert best["id"] not in {r["id"] for r in restored.records()}


def test_reparse_replaces_source_metadata_retains_history_and_clears_old_stats(
    library, monkeypatch, tmp_path
):
    hash_, id_ = ingest(library)
    before, original = library.activity(id_)
    parsed = original.model_copy(deep=True)
    parsed.name, parsed.sport, parsed.parser_version = "Better decoder name", "running", "test-2"
    for p in parsed.samples:
        p.power_w = 300
    monkeypatch.setattr(library_module, "parse", lambda *args: [parsed])
    monkeypatch.setattr(library_module, "PARSER_VERSION", "test-2")
    library.reparse(hash_)
    assert Worker(library).run_one()
    row, source = library.activity(id_)
    assert row["stream_hash"] != before["stream_hash"]
    assert row["analysis_json"] is None
    assert library.records() == []
    assert library.metadata(id_)["effective"] == {"name": parsed.name, "sport": parsed.sport}
    assert source.parser_version == "test-2"
    Worker(library).drain()
    assert len(library.history(id_)["canonical_revisions"]) == 2
    assert library.archive.read_activity(before["stream_path"], before["stream_hash"]) == original
    destination = tmp_path / "versions"
    backup_library(library, destination)
    manifest = verify_backup(destination)
    assert before["stream_path"] in manifest["files"]
    assert row["stream_path"] in manifest["files"]
    assert inspect_library(library)["streams_checked"] == 2
    # Historical streams are verified, even when the current revision is healthy.
    library.archive.resolve(before["stream_path"]).write_bytes(b"corrupt history")
    assert not inspect_library(library)["ok"]


@pytest.mark.parametrize("change", ["count", "boundaries"])
def test_reparse_rejects_ambiguous_multisession_identity(library, monkeypatch, change):
    submitted = library.submit(fit_bytes(sessions=2), "multisport.fit")
    Worker(library).drain()
    before = library.list_activities()
    sessions = [library.activity(r["id"])[1] for r in before]
    sessions.sort(key=lambda a: a.session_index)
    if change == "count":
        sessions.pop()
    else:
        sessions[0].start += timedelta(seconds=1)
    monkeypatch.setattr(library_module, "parse", lambda *args: sessions)
    library.reparse(submitted["import_hash"])
    Worker(library).drain()
    assert library.list_activities() == before
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM decode_runs").fetchone()[0] == 1
        error = c.execute("SELECT error FROM jobs WHERE status='failed'").fetchone()[0]
        assert "session mapping" in error


def test_failed_reparse_keeps_current_results_and_unknown_import_rejected(library, monkeypatch):
    hash_, id_ = ingest(library)
    before = library.records()
    from skrita.parsers import ParseError

    def fail(*args):
        raise ParseError("New parser could not decode recording")

    monkeypatch.setattr(library_module, "parse", fail)
    library.reparse(hash_)
    Worker(library).drain()
    assert library.records() == before
    assert len(library.history(id_)["canonical_revisions"]) == 1
    with pytest.raises(KeyError):
        library.reparse("missing")


def test_reparse_accepts_refined_multisession_end(library, monkeypatch):
    # Sessions are identified by start; a decoder that stops counting a save delay
    # may move an end without changing which leg a user's edits belong to.
    submitted = library.submit(fit_bytes(sessions=2), "multisport.fit")
    Worker(library).drain()
    before = {r["id"] for r in library.list_activities()}
    sessions = sorted((library.activity(id_)[1] for id_ in before), key=lambda a: a.session_index)
    sessions[-1].end -= timedelta(seconds=1)
    monkeypatch.setattr(library_module, "parse", lambda *args: sessions)
    library.reparse(submitted["import_hash"])
    Worker(library).drain()
    assert {r["id"] for r in library.list_activities()} == before
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM decode_runs").fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM jobs WHERE status='failed'").fetchone()[0] == 0


def test_name_edit_preserves_results_and_uses_independent_edit_revision(library):
    _, id_ = ingest(library)
    before_row, source = library.activity(id_)
    before_records = library.records()
    with library.db.connect() as c:
        before_jobs = c.execute("SELECT count(*) FROM jobs").fetchone()[0]
    result = library.update_metadata(id_, MetadataPatch(expected_revision=0, name="Morning ride"))
    after_row, after_source = library.activity(id_)
    assert result["revision"] == 1
    assert after_source == source
    assert after_row["analysis_json"] == before_row["analysis_json"]
    assert after_row["metadata_revision"] == before_row["metadata_revision"]
    assert [{k: v for k, v in r.items() if k != "name"} for r in library.records()] == [
        {k: v for k, v in r.items() if k != "name"} for r in before_records
    ]
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM jobs").fetchone()[0] == before_jobs
    with pytest.raises(ConflictError):
        library.update_metadata(id_, MetadataPatch(expected_revision=0, name="Stale"))
    library.update_metadata(id_, MetadataPatch(expected_revision=1, name=None))
    assert library.metadata(id_)["revision"] == 2
    assert library.metadata(id_)["effective"]["name"] == source.name
    library.update_metadata(id_, MetadataPatch(expected_revision=2, sport="running"))
    assert library.activity(id_)[0]["metadata_revision"] == 3
    assert library.records() == []


def test_name_edit_during_analysis_keeps_calculation_valid(library, monkeypatch):
    _, id_ = ingest(library)
    before, source = library.activity(id_)
    analyze = library_module.analyze

    def rename_during_analysis(activity):
        library.update_metadata(id_, MetadataPatch(expected_revision=0, name="On the ridge"))
        return analyze(activity)

    monkeypatch.setattr(library_module, "analyze", rename_during_analysis)
    with library.db.transaction() as c:
        library._invalidate_analysis(c, id_)
    assert library.records() == []
    library.analyze_activity(id_)
    final, canonical = library.activity(id_)
    assert final["name"] == "On the ridge"
    assert final["analysis_json"] == before["analysis_json"]
    assert final["analysis_input_json"] == before["analysis_input_json"]
    assert canonical == source
    assert library.records()
