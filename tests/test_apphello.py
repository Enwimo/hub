"""The desktop app's contract with the hub (spec of the Mac app, §2.2, §8): who is on the port, and proof on every answer.

Before: the page and "Files" answered on 127.0.0.1 with nothing that tells this hub from any process that took the port
(another account of the same Mac, while the hub was down). Now:
- GET /api/app/hello?nonce=<64 hex> — this machine only, before the page's password: the hub's name, version, language,
  its "Files" address and proof = HMAC-SHA256(<state>/page-local token, nonce);
- every answer of the page and "Files" to a request with X-Hub-Nonce: <32 hex> carries X-Hub-Proof, refusals and
  redirects too; without the header the answers are as before;
- `hub open` opens the app's window of this hub when the app is there (<state>/desktop.json) and it acknowledges within
  10 s; otherwise the browser, as before."""
import tests  # noqa: F401 — keep the machine's settings out (~/.config/hub-core), see tests/__init__.py
import hashlib
import hmac
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import threading
import contextlib
import unittest
from unittest import mock

from core import desktop, instance, pagepass
from modules.files.server import Files
from modules.web.server import Web
from platforms import current

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(ROOT, "bin", "hub")
NONCE = "0123456789abcdef" * 4      # hello: 32 bytes as 64 hex
REQ = "fedcba9876543210" * 2        # X-Hub-Nonce: 16 bytes as 32 hex


def mac(token, nonce, port):
    """What the app computes: the key is the token's ASCII, the message "<nonce>:<the port it asked>"."""
    return hmac.new(token.encode(), f"{nonce}:{port}".encode(), hashlib.sha256).hexdigest()


def ask(port, method, path, headers, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body if isinstance(body, (str, bytes)) or body is None else json.dumps(body), headers)
    r = c.getresponse()
    out = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, out


class Folder(unittest.TestCase):
    def setUp(self):
        self.cfg = tempfile.mkdtemp(prefix="apphello-cfg-")
        self.addCleanup(current.rmtree, self.cfg)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        fast = mock.patch.object(pagepass, "ROUNDS", 1000)
        fast.start()
        self.addCleanup(fast.stop)


class Proof(Folder):
    def test_proof_is_the_hmac_of_the_token_of_this_start(self):
        state = tempfile.mkdtemp(prefix="apphello-state-")
        self.addCleanup(current.rmtree, state)
        self.assertEqual(pagepass.proof(state, REQ, 8787), "")   # the page has not started: no token, no proof
        token = pagepass.new_local(state)
        self.assertEqual(pagepass.proof(state, REQ, 8787), mac(token, REQ, 8787))
        self.assertEqual(pagepass.proof(state, NONCE, 8787), mac(token, NONCE, 8787))
        # the page and "Files" share the token: the port keeps one's proof from passing for the other's
        self.assertNotEqual(pagepass.proof(state, REQ, 8787), pagepass.proof(state, REQ, 8788))
        pagepass.new_local(state)   # a new start of the page: another token, another proof
        self.assertNotEqual(pagepass.proof(state, REQ, 8787), mac(token, REQ, 8787))

    def test_the_nonce_forms(self):
        self.assertTrue(pagepass.hello_nonce(NONCE))
        self.assertTrue(pagepass.request_nonce(REQ))
        for bad in ("", NONCE[:-1], NONCE + "0", NONCE.upper(), "g" * 64, " " + NONCE[1:], None, 5):
            self.assertFalse(pagepass.hello_nonce(bad), bad)
        for bad in ("", REQ[:-1], REQ + "0", REQ.upper(), "z" * 32, NONCE, REQ + "\n", None):
            self.assertFalse(pagepass.request_nonce(bad), bad)


class PageServer(Folder):
    def setUp(self):
        super().setUp()
        self.state = tempfile.mkdtemp(prefix="apphello-web-")
        self.addCleanup(current.rmtree, self.state)
        self.web = Web(self.state)
        self.web.decide_wait = 0
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.web.stop.set)
        self.token = pagepass.local_token(self.state)

    def req(self, method, path, extra=None, body=None, host=None):
        h = {"Host": host or f"localhost:{self.port}", "X-Hub": "1", "Content-Type": "application/json", **(extra or {})}
        return ask(self.port, method, path, h, body)

    def hello(self, nonce=NONCE, **kw):
        return self.req("GET", f"/api/app/hello?nonce={nonce}", **kw)

    def test_hello_names_the_hub_with_proof(self):
        self.assertTrue(self.token)   # the page's start wrote it
        code, head, body = self.hello()
        self.assertEqual(code, 200)
        got = json.loads(body)
        self.assertEqual(got["v"], 1)
        self.assertEqual(got["hub"], "main")
        self.assertEqual(got["proof"], mac(self.token, NONCE, self.port))
        self.assertEqual(got["files"], f"http://127.0.0.1:{instance.port('files', self.state)}")
        self.assertIsInstance(got["name"], str)
        self.assertTrue(got["name"])
        self.assertIsInstance(got["lang"], str)
        self.assertIn("version", got)
        self.assertIsNone(got["desktop_min"])
        self.assertIsNone(got["desktop_ok"])
        self.assertEqual(head["cache-control"], "no-store")
        self.assertEqual(self.hello(host=f"127.0.0.1:{self.port}")[0], 200)

    def test_hello_hands_on_the_delivery_servers_floor_and_last_good_app(self):
        # what the last update pass read of releases.json "desktop" (modules/update/layer.py _desktop)
        os.makedirs(os.path.join(self.state, "layers"), exist_ok=True)
        with open(os.path.join(self.state, desktop.RELEASE), "w") as f:
            json.dump({"version": "1.3.0", "desktop_min": "1.1.0", "desktop_ok": "1.2.1", "other": "x"}, f)
        got = json.loads(self.hello()[2])
        self.assertEqual((got["desktop_min"], got["desktop_ok"]), ("1.1.0", "1.2.1"))
        with open(os.path.join(self.state, desktop.RELEASE), "w") as f:
            json.dump({"version": "1.3.0", "desktop_min": "soon"}, f)          # not a version: none
        got = json.loads(self.hello()[2])
        self.assertEqual((got["desktop_min"], got["desktop_ok"]), (None, None))

    def test_hello_takes_the_hubs_own_title_and_files_port(self):
        self.web.config = lambda: {"title": "Μάπες"}
        with mock.patch.dict(os.environ, {"HUB_FILES_PORT": "18799"}):
            got = json.loads(self.hello()[2])
        self.assertEqual(got["name"], "Μάπες")
        self.assertEqual(got["files"], "http://127.0.0.1:18799")

    def test_hello_refuses_a_wrong_nonce(self):
        for bad in ("", NONCE[:-1], NONCE + "0", NONCE.upper(), "g" * 64, REQ):
            self.assertEqual(self.hello(bad)[0], 400, bad)
        self.assertEqual(self.req("GET", "/api/app/hello")[0], 400)
        self.assertEqual(self.req("GET", f"/api/app/hello?nonce={NONCE}&nonce={REQ}")[0], 400)

    def test_hello_is_for_this_machine_only(self):
        self.assertEqual(self.hello(extra={"X-Forwarded-For": "203.0.113.7"})[0], 403)   # passed on by a proxy
        self.assertEqual(self.hello(host="maps.example.test")[0], 403)   # a foreign name: DNS rebinding
        self.assertEqual(self.hello(extra={"Sec-Fetch-Site": "cross-site", "Origin": "https://example.test"})[0], 403)

    def test_hello_comes_before_the_password_and_tells_nothing_else(self):
        pagepass.set_password("correct horse battery")
        self.assertEqual(self.req("GET", "/api/snapshot")[0], 401)
        code, _, body = self.hello()
        self.assertEqual(code, 200)
        self.assertEqual(set(json.loads(body)), {"v", "hub", "name", "version", "lang", "files", "desktop_min",
                                                  "desktop_ok", "proof"})

    def test_no_token_no_hello(self):
        os.remove(os.path.join(self.state, pagepass.LOCAL))
        code, head, body = self.hello()
        self.assertEqual(code, 503)
        # the app tells "the hub is starting" from "its server is out of threads" by this code (desktop/src/proof.mjs)
        self.assertEqual(json.loads(body)["code"], "starting")

    def test_every_answer_carries_the_proof(self):
        want = mac(self.token, REQ, self.port)
        nonce = {"X-Hub-Nonce": REQ}
        for path in ("/", "/static/js/main.js", "/api/snapshot", "/api/no-such", "/static/no-such.js", "/signin",
                     "/favicon.svg", f"/api/app/hello?nonce={NONCE}", "/api/app/hello?nonce=x"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")
        code, head, _ = self.req("POST", "/api/paths", nonce, {"items": []})
        self.assertEqual((code, head.get("x-hub-proof")), (200, want))
        code, head, _ = self.req("GET", "/api/snapshot", {**nonce, "Sec-Fetch-Site": "cross-site"})
        self.assertEqual((code, head.get("x-hub-proof")), (403, want))   # a refusal too
        pagepass.set_password("correct horse battery")
        for path in ("/", "/api/snapshot", "/static/js/main.js"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")

    def test_the_stream_carries_the_proof(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", "/api/stream", headers={"Host": f"localhost:{self.port}", "X-Hub-Nonce": REQ})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("X-Hub-Proof"), mac(self.token, REQ, self.port))

    def test_the_proof_names_the_port_that_answers_not_the_asked_host(self):
        # a process on another port that passes the app's request on with Host of this port gets this port's proof,
        # which is not what the app expects from the port it asked
        code, head, _ = self.req("GET", "/api/snapshot", {"X-Hub-Nonce": REQ}, host="localhost:8787")
        self.assertEqual(head.get("x-hub-proof"), mac(self.token, REQ, self.port))
        if self.port != 8787:
            self.assertNotEqual(head.get("x-hub-proof"), mac(self.token, REQ, 8787))
        got = json.loads(self.hello(host="localhost:8787")[2])
        self.assertEqual(got["proof"], mac(self.token, NONCE, self.port))

    def test_without_a_nonce_the_answers_are_as_before(self):
        for extra in ({}, {"X-Hub-Nonce": REQ.upper()}, {"X-Hub-Nonce": REQ[:-1]}, {"X-Hub-Nonce": NONCE}):
            code, head, _ = self.req("GET", "/api/snapshot", extra)
            self.assertEqual(code, 200)
            self.assertNotIn("x-hub-proof", head, extra)


class FilesServer(Folder):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="apphello-files-")
        self.addCleanup(current.rmtree, self.dir)
        self.files = Files(config=lambda: {"projects": {}}, state_dir=self.dir)
        self.server = self.files.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, method, path, extra=None, body=None):
        h = {"Host": f"127.0.0.1:{self.port}", "X-Hub": "1", "Content-Type": "application/json", **(extra or {})}
        return ask(self.port, method, path, h, body)

    def test_files_prove_with_the_token_of_their_hub(self):
        nonce = {"X-Hub-Nonce": REQ}
        self.assertNotIn("x-hub-proof", self.req("GET", "/api/roots", nonce)[1])   # its page has not started
        token = pagepass.new_local(self.dir)
        want = mac(token, REQ, self.port)   # its own port: not a proof the page's port would give
        for path in ("/", "/api/roots", "/api/no-such", "/open?path=%2Fnowhere"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")
        code, head, _ = self.req("GET", "/api/roots", {**nonce, "X-Forwarded-For": "203.0.113.7"})
        self.assertEqual((code, head.get("x-hub-proof")), (403, want))
        pagepass.set_password("correct horse battery")
        code, head, _ = self.req("GET", "/api/roots", nonce)
        self.assertEqual((code, head.get("x-hub-proof")), (401, want))
        self.assertNotIn("x-hub-proof", self.req("GET", "/api/roots")[1])   # no nonce: as before


class AppRelease(Folder):
    """What the hub knows of the app's releases (core/desktop.release, broken): the delivery server's "desktop" as the
    update pass read it, and the installed app's own version (its Info.plist)."""

    def setUp(self):
        super().setUp()
        self.state = tempfile.mkdtemp(prefix="apphello-state-")
        self.addCleanup(current.rmtree, self.state)

    def app(self, version):
        import plistlib
        bundle = os.path.join(self.state, "Hub.app")
        os.makedirs(os.path.join(bundle, "Contents"), exist_ok=True)
        with open(os.path.join(bundle, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleShortVersionString": version}, f)
        with open(os.path.join(self.state, desktop.LINK), "w") as f:
            json.dump({"id": "com.icons8.hub.desktop", "path": bundle}, f)

    def release(self, **doc):
        os.makedirs(os.path.join(self.state, "layers"), exist_ok=True)
        with open(os.path.join(self.state, desktop.RELEASE), "w") as f:
            json.dump(doc, f)

    def test_an_app_older_than_the_last_good_one_is_broken(self):
        self.assertIsNone(desktop.broken(self.state))                      # nothing known
        self.app("1.2.0")
        self.assertEqual(desktop.installed_version(self.state), "1.2.0")
        self.assertIsNone(desktop.broken(self.state))                      # no release named
        self.release(version="1.2.1", desktop_ok="1.2.1")
        self.assertEqual(desktop.broken(self.state), {"version": "1.2.0", "ok": "1.2.1"})
        self.app("1.2.1")
        self.assertIsNone(desktop.broken(self.state))
        self.app("1.10.0")                                                 # numbers, not text
        self.release(version="1.10.0", desktop_ok="1.9.0")
        self.assertIsNone(desktop.broken(self.state))

    def test_about_names_a_broken_app_and_the_link_to_the_fixed_one(self):
        web = Web(self.state)
        self.assertIsNone(web.desktop_broken())
        self.app("1.2.0")
        self.release(version="1.2.1", desktop_ok="1.2.1")
        self.assertEqual(web.desktop_broken(), {"version": "1.2.0", "ok": "1.2.1", "download": None})   # no server known
        with open(os.path.join(self.state, "layers", "deliver.json"), "w") as f:
            json.dump({"url": "https://deliver.example.test", "key": "a-build-key-0123456789"}, f)
        with mock.patch("platform.machine", return_value="arm64"):
            got = web.desktop_broken()
        self.assertEqual(got["download"], "https://deliver.example.test/i/a-build-key-0123456789/Hub-mac-arm64.dmg")
        with open(os.path.join(self.state, "layers", "deliver.json"), "w") as f:
            json.dump({"url": "https://example.github.io/hub"}, f)       # the open build: its pages
        self.assertEqual(web.desktop_broken()["download"], "https://example.github.io/hub/")

    def test_the_update_pass_keeps_the_apps_part_of_releases_json(self):
        from modules.update import layer
        up = layer.LayerUpdater.__new__(layer.LayerUpdater)
        up.state_dir = self.state
        os.makedirs(os.path.join(self.state, "layers"), exist_ok=True)
        up._desktop({"channels": {}, "desktop": {"version": "1.3.0", "desktop_min": "1.0.0", "desktop_ok": "1.2.0",
                                                 "builds": {"mac-arm64": {}}, "notes": {"en": "x"}}})
        self.assertEqual(desktop.release(self.state), {"version": "1.3.0", "desktop_min": "1.0.0", "desktop_ok": "1.2.0"})
        # numbers only, as the app compares them: a suffix the app would never take is not kept
        up._desktop({"desktop": {"version": "1.3.1", "desktop_min": "2.0.0-rc.1", "desktop_ok": "1.2.3-beta"}})
        self.assertEqual(desktop.release(self.state), {"version": "1.3.1"})
        up._desktop({"channels": {}})                                       # the server names no app any more
        self.assertEqual(desktop.release(self.state), {})
        self.assertFalse(os.path.exists(os.path.join(self.state, desktop.RELEASE)))
        # the record is only shown (the hello, "About the hub"): a disk that cannot take it never stops the hub's update
        # — and the old record does not pass for the server's current one (a raised desktop_ok would go unseen)
        up._desktop({"desktop": {"version": "1.3.1", "desktop_ok": "1.1.0"}})
        with mock.patch("core.catalog.write_private", side_effect=OSError(28, "No space left on device")):
            up._desktop({"desktop": {"version": "1.4.0", "desktop_ok": "1.3.1"}})
        self.assertEqual(desktop.release(self.state), {})
        up._desktop({"desktop": {"version": "1.3.1"}})
        with mock.patch("modules.update.layer.os.unlink", side_effect=PermissionError(13, "read-only")):
            up._desktop({})


class OpenTheApp(unittest.TestCase):
    """core/desktop.open_app: the app's window by icons8-hub://open, acknowledged by the app in <state>/desktop-open.ack."""
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="apphello-open-")
        self.addCleanup(current.rmtree, self.state)
        self.app = os.path.join(self.state, "Applications", "Hub.app")
        os.makedirs(self.app)
        self.calls = []

    def link(self, data):
        with open(os.path.join(self.state, desktop.LINK), "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def runner(self, ack=True, code=0, nonce=None):
        def run(cmd, **kw):
            self.calls.append(cmd)
            url = cmd[-1]
            if ack:
                with open(os.path.join(self.state, desktop.ACK), "w") as f:
                    f.write((nonce or url.rsplit("ack=", 1)[1]) + "\n")
            return subprocess.CompletedProcess(cmd, code, "", "")
        return run

    def opened(self, run=None, name=None, os_name="mac", wait=10):
        return desktop.open_app(self.state, name, run=run or self.runner(), os_name=os_name, wait=wait, step=0.01)

    def test_no_app_no_open(self):
        self.assertIsNone(self.opened())   # no desktop.json
        self.assertEqual(self.calls, [])
        for bad in ("{", "[]", {"path": 5}, {"bundle_id": "com.example.hub"}, {"path": "Hub.app"},
                    {"path": os.path.join(self.state, "nowhere", "Hub.app")}, {"path": self.state}):
            self.link(bad)
            self.assertIsNone(self.opened(), bad)
        self.assertEqual(self.calls, [])

    def test_only_on_a_mac(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertIsNone(self.opened(os_name="linux"))
        self.assertIsNone(self.opened(os_name="windows"))
        self.assertEqual(self.calls, [])

    def test_the_app_acknowledges_its_window(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(), desktop.OPENED)
        (cmd,) = self.calls
        self.assertEqual(cmd[:3], ["open", "-a", self.app])
        url = cmd[3]
        self.assertRegex(url, r"^icons8-hub://open\?hub=main&ack=[0-9a-f]{32}$")
        self.assertEqual(self.opened(name="maps"), desktop.OPENED)
        self.assertRegex(self.calls[-1][3], r"^icons8-hub://open\?hub=maps&ack=[0-9a-f]{32}$")
        self.assertNotEqual(self.calls[0][3], self.calls[1][3])   # a new nonce each time

    def test_silence_or_a_stale_ack_is_the_browser(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(self.runner(ack=False), wait=0.2), desktop.SILENT)
        self.assertEqual(self.opened(self.runner(nonce="0" * 32), wait=0.2), desktop.SILENT)   # someone else's ack
        self.assertEqual(self.opened(self.runner(ack=False, code=1), wait=0.2), desktop.FAILED)

        def broken(cmd, **kw):
            raise OSError("no open")
        self.assertEqual(self.opened(broken, wait=0.2), desktop.FAILED)

        def hangs(cmd, **kw):
            self.calls.append(kw.get("timeout"))
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        self.assertEqual(self.opened(hangs, wait=0.2), desktop.SILENT)
        self.assertLessEqual(self.calls[-1], 0.2)   # one wait for the whole step, not `open`'s and then the ack's

    def test_an_old_ack_does_not_count(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(), desktop.OPENED)
        with open(os.path.join(self.state, desktop.ACK)) as f:
            old = f.read().strip()
        self.assertEqual(self.opened(self.runner(nonce=old), wait=0.2), desktop.SILENT)


class HubOpen(unittest.TestCase):
    """`hub open`: the app's window first, the browser when there is no app or it did not answer."""
    def load(self):
        loader = importlib.machinery.SourceFileLoader("hub_cli", HUB)
        hub = importlib.util.module_from_spec(importlib.util.spec_from_loader("hub_cli", loader))
        loader.exec_module(hub)
        hub.STATE, hub.ME, hub.OUTSIDER = tempfile.mkdtemp(prefix="apphello-cli-"), None, None
        self.addCleanup(current.rmtree, hub.STATE)
        return hub

    def run_open(self, app, printing=False):
        hub = self.load()
        browser, out, err = [], io.StringIO(), io.StringIO()
        with mock.patch.object(hub.platforms.current, "service_unit", return_value=None), \
                mock.patch.object(hub, "page_answers", return_value=True), \
                mock.patch.object(hub.platforms.current, "has_browser", return_value=True), \
                mock.patch.object(desktop, "open_app", return_value=app) as opened, \
                mock.patch("webbrowser.open", side_effect=lambda url: browser.append(url) or True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            hub.service_cmd("open", printing=printing)
        return opened, browser, err.getvalue()

    def test_the_app_opens_the_window(self):
        opened, browser, err = self.run_open(desktop.OPENED)
        opened.assert_called_once()
        self.assertEqual((browser, err), ([], ""))

    def test_no_app_is_the_browser(self):
        opened, browser, err = self.run_open(None)
        opened.assert_called_once()
        self.assertEqual((len(browser), err), (1, ""))   # no app: the browser as before, nothing to say

    def test_an_app_that_did_not_come_is_said_then_the_browser(self):
        for got in (desktop.SILENT, desktop.FAILED):
            opened, browser, err = self.run_open(got)
            self.assertEqual(len(browser), 1, got)
            self.assertIn("Hub", err)
        self.assertNotEqual(self.run_open(desktop.SILENT)[2], self.run_open(desktop.FAILED)[2])

    def test_print_does_not_open_the_app(self):
        opened, browser, _ = self.run_open(desktop.OPENED, printing=True)
        opened.assert_not_called()
        self.assertEqual(browser, [])


if __name__ == "__main__":
    unittest.main()
