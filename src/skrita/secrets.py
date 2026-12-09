"""Read secrets from the operating-system credential store. Never log values."""

import subprocess
import sys

GARMIN_KEY_SERVICE = "skrita.garmin.personal-api-key"


def keychain_secret(service: str) -> str | None:
    """Return a macOS Keychain generic-password value, or None if absent/unsupported.

    The login keychain is unlocked while the user is logged in, so background
    reads need no prompt once the item exists.
    """
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def garmin_key() -> str | None:
    return keychain_secret(GARMIN_KEY_SERVICE)
