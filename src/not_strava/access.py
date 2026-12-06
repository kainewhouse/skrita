"""Explicit personal-server access, separate from Garmin provider credentials."""

import os
import secrets
import stat
from pathlib import Path


def create_access_token(path: Path) -> None:
    # Never print the token or overwrite an existing credential.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as output:
        output.write(secrets.token_urlsafe(32) + "\n")
        output.flush()
        os.fsync(output.fileno())


def read_access_token(path: Path) -> str:
    if path.is_symlink():
        raise ValueError("Access token must be a regular private file")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("Access token file must have private permissions (chmod 600)")
    if info.st_size > 1024:
        raise ValueError("Invalid access token file")
    token = path.read_text().strip()
    if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError(
            "Access token must contain at least 32 ASCII characters without whitespace"
        )
    return token
