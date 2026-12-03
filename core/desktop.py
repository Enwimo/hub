"""The desktop app of the hub (spec of the Mac app §8): what the core knows of it — the app writes <state>/desktop.json
(its id and path) when it is there; `hub open` opens the app's window of this hub through agentshub://open and waits up
to WAIT s for the app to acknowledge it in <state>/desktop-open.ack (the nonce of the link, one line). No app, the app
did not answer, not a Mac — False, and `hub open` opens the browser, as before.

The link only navigates (the app drops what it does not know): a site can open agentshub:// too."""
import json
import os
import platform
import secrets
import subprocess
import time

LINK = "desktop.json"
ACK = "desktop-open.ack"
WAIT = 10        # s: the app shows its window or the browser opens
STEP = 0.1


def app_path(state_dir):
    """The app's bundle from <state>/desktop.json when it is there on disk, else None."""
    try:
        with open(os.path.join(state_dir, LINK), encoding="utf-8") as f:
            data = json.loads(f.read(64 * 1024))
    except (OSError, ValueError):
        return None
    path = data.get("path") if isinstance(data, dict) else None
    if not isinstance(path, str) or not os.path.isabs(path) or not path.rstrip("/").endswith(".app"):
        return None
    return path if os.path.isdir(path) else None


def _acked(state_dir, nonce):
    try:
        with open(os.path.join(state_dir, ACK), encoding="utf-8") as f:
            return f.read(200).strip() == nonce
    except (OSError, UnicodeDecodeError):
        return False


def open_app(state_dir, name=None, run=subprocess.run, system=None, wait=WAIT, step=STEP):
    """Open the app's window of this hub (name: its instance name, None — the main hub). -> True when the app
    acknowledged it within wait s; False — no app here, it did not start or did not answer: the browser then."""
    if (system or platform.system()) != "Darwin":
        return False
    path = app_path(state_dir)
    if not path:
        return False
    nonce = secrets.token_hex(16)
    url = f"agentshub://open?hub={name or 'main'}&ack={nonce}"
    try:
        if run(["open", "-a", path, url], capture_output=True, timeout=wait).returncode != 0:
            return False
    except (OSError, subprocess.SubprocessError):
        return False
    end = time.monotonic() + wait
    while True:
        if _acked(state_dir, nonce):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(step)
