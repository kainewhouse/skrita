import gzip
import hashlib
import os
import tempfile
from pathlib import Path

from not_strava.models import Activity


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".writing-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


class Archive:
    def __init__(self, root: Path):
        self.root = root

    def resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("Archive path escapes the data directory")
        return path

    def original(self, data: bytes, extension: str) -> tuple[str, str]:
        hash_ = digest(data)
        relative = f"originals/{hash_[:2]}/{hash_}{extension}"
        self._store(relative, data)
        return hash_, relative

    def canonical(self, activity: Activity) -> tuple[str, str]:
        data = activity.model_dump_json().encode()
        hash_ = digest(data)
        relative = f"streams/{hash_[:2]}/{hash_}.json.gz"
        self._store(relative, gzip.compress(data, mtime=0))
        return hash_, relative

    def _store(self, relative: str, data: bytes):
        path = self.resolve(relative)
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError("Existing content-addressed archive file is corrupt")
        else:
            atomic_write(path, data)

    def read_activity(self, relative: str, expected_hash: str) -> Activity:
        data = gzip.decompress(self.resolve(relative).read_bytes())
        if digest(data) != expected_hash:
            raise ValueError("Canonical activity checksum mismatch")
        return Activity.model_validate_json(data)
