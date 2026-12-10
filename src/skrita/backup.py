"""Consistent online snapshots of SQLite plus its immutable referenced blobs."""

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

from skrita.config import Settings
from skrita.jobs import now_iso
from skrita.library import Library
from skrita.photo_store import photo_blob_lock, referenced_photo_paths
from skrita.storage import digest


def backup_library(library: Library, destination: Path) -> dict:
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(library.settings.data_dir.resolve()):
        raise ValueError("Backup destination must be new and outside the library directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".skrita-backup-", dir=destination.parent))
    try:
        # Pin mutable photo retention before snapshotting. Cleanup in another
        # process must not unlink files referenced by this snapshot while copying.
        with photo_blob_lock(library):
            db_copy = staging / "library.sqlite3"
            with library.db.connect() as source, sqlite3.connect(db_copy) as target:
                source.backup(target)
            with sqlite3.connect(db_copy) as db:
                originals = [row[0] for row in db.execute("SELECT original_path FROM imports")]
                streams = [row[0] for row in db.execute("SELECT stream_path FROM activities")]
                streams.extend(
                    row[0] for row in db.execute("SELECT stream_path FROM canonical_revisions")
                )
                photos = referenced_photo_paths(db)
            paths = ["library.sqlite3", *sorted(set(originals + streams + photos))]
            for relative in paths[1:]:
                target_path = staging / relative
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(library.archive.resolve(relative), target_path)
        manifest = {
            "format_version": 1,
            "created_at": now_iso(),
            "files": {relative: digest((staging / relative).read_bytes()) for relative in paths},
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        staging.rename(destination)
        return {"destination": str(destination), "files": len(paths)}
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def verify_backup(source: Path) -> dict:
    source = source.resolve()
    manifest = json.loads((source / "manifest.json").read_text())
    if manifest.get("format_version") != 1 or "library.sqlite3" not in manifest.get("files", {}):
        raise ValueError("Unsupported or incomplete backup manifest")
    for relative, expected in manifest["files"].items():
        path = (source / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(source) or path.is_symlink():
            raise ValueError("Unsafe backup path")
        if digest(path.read_bytes()) != expected:
            raise ValueError("Backup checksum mismatch")
    with sqlite3.connect(f"file:{source / 'library.sqlite3'}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Backup database integrity check failed")
        required = {row[0] for row in db.execute("SELECT original_path FROM imports")}
        required.update(row[0] for row in db.execute("SELECT stream_path FROM activities"))
        # Backups from before migration 005 remain restorable.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='canonical_revisions'").fetchone():
            required.update(
                row[0] for row in db.execute("SELECT stream_path FROM canonical_revisions")
            )
        required.update(referenced_photo_paths(db))
        if not required.issubset(manifest["files"]):
            raise ValueError("Backup is missing files referenced by the database")
    return manifest


def restore_library(source: Path, destination: Path) -> dict:
    manifest = verify_backup(source)
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("Restore destination must not already exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".skrita-restore-", dir=destination.parent))
    try:
        for relative in manifest["files"]:
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / relative, target)
        library = Library(Settings(staging))
        with library.db.transaction() as c:
            c.execute("UPDATE jobs SET lease_until=0,worker_id=NULL WHERE status='running'")
        staging.rename(destination)
        return {"destination": str(destination), "files": len(manifest["files"])}
    finally:
        if staging.exists():
            shutil.rmtree(staging)
