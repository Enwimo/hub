"""The desktop app (desktop/): its own checks in Node.

- desktop/test/*.test.mjs — the main process's decisions without a window (what a window may load, open, be granted;
  the proof of the hub; the hubs of the machine; where a window comes back; the status screen; the fuses; the menus,
  the "waiting" number, the shortcut, the app's settings, the Hub menu's commands, the screens' bridge). Need Node
  only: one test here per file.
- desktop/e2e/*.e2e.mjs — the real Electron against a stand-in hub, driven by Playwright. Need desktop/node_modules
  (`npm run setup` in desktop/) and a display: Xvfb on Linux (xvfb-run), the screen on a Mac."""
import tests  # noqa: F401 — keep the machine's settings out
import platforms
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
EXPECTED = ("csp", "fuses", "hubcmd", "hubs", "install", "loginstart", "menus", "policy", "proof", "screens", "screenshare", "settings", "shortcut", "ui",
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
    def test_e2e_screen(self):
        """node --test desktop/e2e/screen.e2e.mjs: a page's getDisplayMedia → the app's picker → the one source chosen, real
        frames, video only; Cancel, a nested frame, a second ask, a reload, the right of the system denied"""
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        self.run_file(DESKTOP / "e2e" / "screen.e2e.mjs", timeout=600, wrap=wrap)

    @unittest.skipUnless(ELECTRON.exists(), "no Electron in desktop/node_modules (npm run setup in desktop/)")
    @unittest.skipUnless(sys.platform == "darwin" or (XVFB and os.name == "posix"), "no display: xvfb-run is needed")
    def test_e2e_install(self):
        """node --test desktop/e2e/install.e2e.mjs: the first run's install screen over the line's own install.sh and a
        stand-in delivery server, the repair, a hub that does not start, the link with the service, Remove the hub…"""
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        self.run_file(DESKTOP / "e2e" / "install.e2e.mjs", timeout=600, wrap=wrap)


class PageHashes(unittest.TestCase):
    """The page names the hashes of its inline scripts (X-Hub-Script-Hashes): exactly those of the document it sends,
    so the app's policy lets them run and nothing else inline."""

    def test_the_header_names_every_inline_script_of_the_page_and_only_them(self):
        import base64
        import hashlib
        import http.client
        import re
        import tempfile
        import threading
        from modules.web import pagecache
        from modules.web.server import Web
        from tests.test_web import ReadySetup
        state = tempfile.mkdtemp(prefix="hub-desktop-hashes-")
        self.addCleanup(platforms.current.rmtree, state)
        web = Web(state)
        web._setup = ReadySetup()
        web.came_told = True
        server = web.serve(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        c.request("GET", "/", headers={"Host": f"127.0.0.1:{server.server_address[1]}"})
        r = c.getresponse()
        body = r.read().decode()
        named = (r.getheader("X-Hub-Script-Hashes") or "").split()
        c.close()
        self.assertEqual(r.status, 200)
        inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", body, re.S)
        self.assertGreaterEqual(len(inline), 1, "the page has no inline script: the header has nothing to name")
        want = ["'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'" for s in inline]
        self.assertEqual(named, list(dict.fromkeys(want)))
        x = "'sha256-LXEWQrcmsEQBYnyp+6wy9chTD7GQPMTbAiWHF5IaSIE='"   # sha256 of "x"
        self.assertEqual(pagecache.inline_hashes('<script src="/a.js"></script><script>x</script><script>x</script>'), [x])
        # read as a browser reads it: data-src is not src, ">" inside quotes does not end the tag, a comment is no script
        self.assertEqual(pagecache.inline_hashes('<script data-src="/a.js">x</script>'), [x])
        self.assertEqual(pagecache.inline_hashes('<script type="module" data-x="a>b">x</script>'), [x])
        self.assertEqual(pagecache.inline_hashes('<!-- <script>y</script> --><script SRC="/b.js"></script>'), [])


@unittest.skipUnless(NODE, "Node is required for the desktop app's checks")
@unittest.skipUnless(ELECTRON.exists(), "no Electron in desktop/node_modules (npm run setup in desktop/)")
@unittest.skipUnless(sys.platform == "darwin" or (XVFB and os.name == "posix"), "no display: xvfb-run is needed")
class PageUnderPolicy(unittest.TestCase):
    """The hub's real page in a window under the app's content policy (desktop/src/csp.mjs): it must load and go through
    its views with no violation — no eval, nothing from other origins, its own inline scripts only by the hashes the
    server names. A violation here is a page change that would break in the app."""

    def setUp(self):
        import tempfile
        import threading
        from core import journal
        from modules.web.server import Web
        from tests.test_web import ReadySetup
        self.state = tempfile.mkdtemp(prefix="hub-desktop-csp-")
        self.addCleanup(platforms.current.rmtree, self.state)
        j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        j.append("session.requested", "maps", {"session_id": "s-maps", "cwd": "/home/x/maps"})
        j.append("session.started", "maps", {})
        self.web = Web(self.state)
        self.web.decide_wait = 0
        self.web._setup = ReadySetup()
        self.web.came_told = True
        self.server = self.web.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self.web.tail.run, args=(self.web.stop,), daemon=True).start()

        def stop():
            self.web.stop.set()
            self.server.shutdown()
            self.server.server_close()
        self.addCleanup(stop)

    def test_the_page_goes_through_its_views_with_no_violation(self):
        import json
        url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        wrap = () if sys.platform == "darwin" else (XVFB, "-a")
        r = subprocess.run([*wrap, NODE, "e2e/page-csp.mjs", url], cwd=DESKTOP, capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        got = json.loads(r.stdout)
        self.assertGreater(got["seen"]["nodes"], 50, "the page did not render")
        self.assertEqual(got["reports"], [])


# the checks of the main process's Mac code: POSIX paths of the Mac (~/.local/bin, /Applications), 0600 files, the
# system's bash, the source read line by line — the app is built for macOS only, Windows has none of them
POSIX_ONLY = {"hubcmd", "install", "settings", "ui"}


def _check(path):
    def test(self):
        if os.name == "nt" and path.name.removesuffix(".test.mjs") in POSIX_ONLY:
            self.skipTest("the Mac app's own code: POSIX paths, modes and bash (the app is built for macOS only)")
        self.run_file(path)
    test.__doc__ = f"node --test desktop/test/{path.name}"
    return test


for _path in FILES:   # one test per file: a red one names its file
    setattr(Desktop, "test_" + _path.name.removesuffix(".test.mjs").replace("-", "_"), _check(_path))
