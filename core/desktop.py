"""The desktop app of the hub (spec of the Mac app §8): what the core knows of it — the app writes <state>/desktop.json
(its id and path) when it is there; `hub open` opens the app's window of this hub through icons8-hub://open and waits up
to WAIT s for the app to acknowledge it in <state>/desktop-open.ack (the nonce of the link, one line). No app, the app
did not answer, not a Mac — False, and `hub open` opens the browser, as before.

The link only navigates (the app drops what it does not know): a site can open icons8-hub:// too.

Of the app's releases the core knows nothing: the app learns of a new one from GitHub itself (desktop/src/update.mjs).
The one thing a hub says of the app is its own floor, APP_MIN (hello's desktop_min): the oldest app this code works
with — None while any app with hello v1 does; a layer that needs something new of the app raises it, and the app below
it asks its person to update."""
import json
import os
import re
import secrets
import subprocess
import time

import platforms

LINK = "desktop.json"
ACK = "desktop-open.ack"
WAIT = 10        # s: the app shows its window or the browser opens
STEP = 0.1
# numbers only, as the app is built (CFBundleVersion) and compares them (desktop/src/update.mjs)
VERSION = re.compile(r"\d+\.\d+\.\d+")
APP_MIN = None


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


OPENED, SILENT, FAILED = "opened", "silent", "failed"


def open_app(state_dir, name=None, run=subprocess.run, os_name=None, wait=WAIT, step=STEP):
    """Open the app's window of this hub (name: its instance name, None — the main hub), all within wait s. ->
    OPENED — the app acknowledged it; SILENT — it started but did not acknowledge in time; FAILED — `open` could not
    start it; None — no app here (or not a Mac). Anything but OPENED: the browser then."""
    if (os_name or platforms.current.APP_OS) != "mac":
        return None
    path = app_path(state_dir)
    if not path:
        return None
    end = time.monotonic() + wait
    nonce = secrets.token_hex(16)
    url = f"icons8-hub://open?hub={name or 'main'}&ack={nonce}"
    try:
        if run(["open", "-a", path, url], capture_output=True, timeout=wait).returncode != 0:
            return FAILED
    except subprocess.TimeoutExpired:
        return SILENT
    except (OSError, subprocess.SubprocessError):
        return FAILED
    while True:
        if _acked(state_dir, nonce):
            return OPENED
        if time.monotonic() >= end:
            return SILENT
        time.sleep(step)
