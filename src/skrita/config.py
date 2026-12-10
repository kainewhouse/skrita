import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    max_file_bytes: int = 100 * 1024 * 1024
    max_samples: int = 500_000
    poll_seconds: float = 30.0
    access_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]", "testserver")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(data_dir=Path(os.environ.get("SKRITA_DATA_DIR", "data")).resolve())

    @property
    def db_path(self) -> Path:
        return self.data_dir / "library.sqlite3"

    @property
    def inbox(self) -> Path:
        return self.data_dir / "inbox"

    def initialize(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in ("originals", "streams", "inbox", "photos"):
            (self.data_dir / name).mkdir(exist_ok=True, mode=0o700)
