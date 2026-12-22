"""Run the server (web app, worker and Garmin sync) at login as a macOS LaunchAgent.

The agent runs in the user's login session, so the login Keychain is available
for the Garmin key. launchd restarts it if it exits.
"""

import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

LABEL = "local.skrita.server"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def definition(
    data_dir: Path,
    port: int,
    access_token_file: Path | None = None,
    allow_hosts: tuple[str, ...] = (),
    coach: bool = False,
) -> dict:
    executable = Path(sys.executable).with_name("skrita")
    if not executable.exists():
        raise ValueError(f"Cannot find the skrita command next to {sys.executable}")
    data_dir = data_dir.resolve()
    logs = data_dir / "logs"
    return {
        "Label": LABEL,
        "ProgramArguments": [
            str(executable),
            "--data-dir",
            str(data_dir.resolve()),
            "serve",
            "--port",
            str(port),
            *(
                ["--access-token-file", str(access_token_file.resolve())]
                if access_token_file
                else []
            ),
            *[arg for host in allow_hosts for arg in ("--allow-host", host)],
            *(["--coach"] if coach else []),
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        # Standard, not Background: Background throttles CPU/I/O and made
        # interactive API reads (e.g. /api/home) 5-20x slower.
        "ProcessType": "Standard",
        "WorkingDirectory": str(data_dir.resolve()),
        "StandardOutPath": str(logs / "server.log"),
        "StandardErrorPath": str(logs / "server.log"),
    }


def _launchctl(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, check=check)


def install(
    data_dir: Path,
    port: int,
    access_token_file: Path | None = None,
    allow_hosts: tuple[str, ...] = (),
    coach: bool = False,
) -> dict:
    if sys.platform != "darwin":
        raise ValueError("Login service installation is only supported on macOS")
    if allow_hosts and not access_token_file:
        raise ValueError("Extra hosts (for example Tailscale) require --access-token-file")
    spec = definition(data_dir, port, access_token_file, allow_hosts, coach)
    (data_dir / "logs").mkdir(parents=True, exist_ok=True, mode=0o700)
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _stop()  # replace any running version
    with path.open("wb") as handle:
        plistlib.dump(spec, handle)
    _launchctl("bootstrap", _domain(), str(path))
    return status()


def _stop(timeout_s: float = 20) -> None:
    """bootout returns before the job is gone; bootstrap fails until it is."""
    _launchctl("bootout", f"{_domain()}/{LABEL}", check=False)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _launchctl("print", f"{_domain()}/{LABEL}", check=False).returncode != 0:
            return
        time.sleep(0.5)
    raise ValueError("The previous Skrita service did not stop; try again")


def uninstall() -> dict:
    _stop()
    plist_path().unlink(missing_ok=True)
    return status()


def status() -> dict:
    path = plist_path()
    result = _launchctl("print", f"{_domain()}/{LABEL}", check=False)
    info = {"installed": path.exists(), "loaded": result.returncode == 0, "plist": str(path)}
    if path.exists():
        spec = plistlib.loads(path.read_bytes())
        info["command"] = " ".join(spec["ProgramArguments"])
        info["log"] = spec.get("StandardOutPath")
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith(("state =", "pid =", "last exit code =")):
            key, value = (part.strip() for part in line.split("=", 1))
            info[key.replace(" ", "_")] = value
    return info
