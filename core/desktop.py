"""The desktop app of the hub (spec of the Mac app §8): what the core knows of it — the app writes <state>/desktop.json
(its id and path) when it is there; `hub open` opens the app's window of this hub through icons8-hub://open and waits up
to WAIT s for the app to acknowledge it in <state>/desktop-open.ack (the nonce of the link, one line). No app, the app
did not answer, not a Mac — False, and `hub open` opens the browser, as before.

The link only navigates (the app drops what it does not know): a site can open icons8-hub:// too."""
import json
import os
import plistlib
import re
import secrets
import subprocess
import time

import platforms

LINK = "desktop.json"
ACK = "desktop-open.ack"
WAIT = 10        # s: the app shows its window or the browser opens
STEP = 0.1
# the desktop app's part of the delivery server's releases.json, as the last update pass read it
# (modules/update/layer.py): {version, desktop_min?, desktop_ok?}
RELEASE = os.path.join("layers", "desktop-release.json")
# numbers only: the app is built so (tools/package/desktop.py) and compares so (desktop/src/update.mjs); a suffix would
# be one it never takes, and appcode.version_key would put "1.2.3-rc1" above "1.2.3"
VERSION = re.compile(r"\d+\.\d+\.\d+")


def release(state_dir):
    """{version, desktop_min?, desktop_ok?} the delivery server last named, {} when it names none (or a hub of git)."""
    try:
        with open(os.path.join(state_dir, RELEASE), encoding="utf-8") as f:
            data = json.loads(f.read(64 * 1024))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in ("version", "desktop_min", "desktop_ok") and isinstance(v, str)
            and VERSION.fullmatch(v)}


def installed_version(state_dir):
    """The version of the app desktop.json names (its Info.plist), None when there is none."""
    path = app_path(state_dir)
    if not path:
        return None
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            v = plistlib.load(f).get("CFBundleShortVersionString")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return v if isinstance(v, str) and VERSION.fullmatch(v) else None


def broken(state_dir):
    """{version, ok}: the installed app is older than the delivery server's desktop_ok (a release that broke was taken
    back): the page offers the fixed one. None otherwise."""
    from core import appcode
    have, ok = installed_version(state_dir), release(state_dir).get("desktop_ok")
    if have and ok and appcode.version_key(have) < appcode.version_key(ok):
        return {"version": have, "ok": ok}
    return None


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
