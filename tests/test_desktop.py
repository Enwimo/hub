"""The desktop app (desktop/): its own checks in Node.

- desktop/test/*.test.mjs — the main process's decisions without a window (what a window may load, open, be granted;
  the proof of the hub; the hubs of the machine; where a window comes back; the status screen; the fuses; the menus,
  the "waiting" number, the shortcut, the app's settings, the Hub menu's commands, the screens' bridge). Need Node
  only: one test here per file.
- desktop/e2e/*.e2e.mjs — the real Electron against a stand-in hub, driven by Playwright. Need desktop/node_modules
  (`npm run setup` in desktop/) and a display: Xvfb on Linux (xvfb-run), the screen on a Mac."""
import tests  # noqa: F401 — keep the machine's settings out
from pathlib import Path
import os
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
NODE = shutil.which("node")
FILES = sorted((DESKTOP / "test").glob("*.test.mjs"))
EXPECTED = ("fuses", "hubcmd", "hubs", "install", "menus", "policy", "proof", "screens", "settings", "shortcut", "ui",
            "waiting")
ELECTRON = DESKTOP / "node_modules" / "electron" / "dist" / (
    "Electron.app/Contents/MacOS/Electron" if sys.platform == "darwin" else "electron")
XVFB = shutil.which("xvfb-run")


@unittest.skipUnless(NODE, "Node is required for the desktop app's checks")
class Desktop(unittest.TestCase):
    def run_file(self, path, timeout=60, wrap=()):
        result = subprocess.run([*wrap, NODE, "--test", "--test-concurrency=1", str(path.relative_to(DESKTOP))],
                                cwd=DESKTOP, capture_output=True, text=True, timeout=timeout)
        self.assertEqual(result.returncode, 0, (result.stdout[-6000:] + "\n" + result.stderr[-2000:]).strip())

    def test_every_check_file_is_there(self):
        names = {f.name.removesuffix(".test.mjs") for f in FILES}
        self.assertEqual(sorted(set(EXPECTED) - names), [], "a check file is missing: its checks would not run")

    @unittest.skipUnless(ELECTRON.exists(), "no Electron in desktop/node_modules (npm run setup in desktop/)")
    @unittest.skipUnless(sys.platform == "darwin" or (XVFB and os.name == "posix"), "no display: xvfb-run is needed")
    def test_e2e(self):
        """node --test desktop/e2e/app.e2e.mjs (Electron, Playwright, a stand-in hub)"""
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        self.run_file(DESKTOP / "e2e" / "app.e2e.mjs", timeout=600, wrap=wrap)

    @unittest.skipUnless(ELECTRON.exists(), "no Electron in desktop/node_modules (npm run setup in desktop/)")
    @unittest.skipUnless(sys.platform == "darwin" or (XVFB and os.name == "posix"), "no display: xvfb-run is needed")
    def test_e2e_native(self):
        """node --test desktop/e2e/native.e2e.mjs: the Mac's menus, number, Dock, shortcut, settings, find bar, quit sheet
        (the Mac's file runs on Linux too: HUB_DESKTOP_PLATFORM=darwin)"""
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        self.run_file(DESKTOP / "e2e" / "native.e2e.mjs", timeout=600, wrap=wrap)

    @unittest.skipUnless(ELECTRON.exists(), "no Electron in desktop/node_modules (npm run setup in desktop/)")
    @unittest.skipUnless(sys.platform == "darwin" or (XVFB and os.name == "posix"), "no display: xvfb-run is needed")
    def test_e2e_install(self):
        """node --test desktop/e2e/install.e2e.mjs: the first run's install screen over the line's own install.sh and a
        stand-in delivery server, the repair, a hub that does not start, the link with the service, Remove the hub…"""
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        self.run_file(DESKTOP / "e2e" / "install.e2e.mjs", timeout=600, wrap=wrap)


def _check(path):
    def test(self):
        self.run_file(path)
    test.__doc__ = f"node --test desktop/test/{path.name}"
    return test


for _path in FILES:   # one test per file: a red one names its file
    setattr(Desktop, "test_" + _path.name.removesuffix(".test.mjs").replace("-", "_"), _check(_path))
