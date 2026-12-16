"""The desktop app's side of the page (desktop/README.md, Mac app spec §2.2), kept out of server.py.

- GET /api/app/hello?nonce=<64 hex> from this machine: who is on this port — the hub's name, version and language, its
  "Files" address, the oldest app its code works with (core/desktop.APP_MIN) and the proof that this is the hub whose
  token the app reads (core/pagepass.proof). The same address answers a paired phone (modules/connect/web.py): a request
  that came through the phone's channel goes on to the phone's handler, never here — the phone sends no nonce and is
  not on this machine, so the desktop app's answer would refuse it.
- X-Hub-Proof on every response: the app checks each answer, not only hello (a process may take the port later).
- X-Hub-Script-Hashes with the page: its inline scripts, which the app's window policy allows by hash; a browser
  ignores it. Sent even when empty ("this page names its inline scripts"): an older server sends none.

hello's v is the contract's version: a new field keeps it, a changed meaning is a new v.
"""
import json
import os
import time
from urllib.parse import parse_qs, urlparse

# at the module's top, loaded with the page server: a server that runs on while its files are rolled back to a release
# without core/desktop.py (tests/test_mixed_versions) still answers — a lazy import would fail then
from core import appwatch, desktop, i18n, instance, pagepass, version
from modules.connect import web as connectweb
from modules.tailnet import access

PATH = "/api/app/hello"
_release = {}   # state dir -> (until, version)


def first(web, handler):
    """What the page answers before any of its gates (do_GET's first step): a cross-site request's refusal, and the
    desktop app's hello (before the page's password: the app must learn whose port this is first). True — answered."""
    if access.cross_site(handler):
        handler.send(403, handler.err(handler.t("web.srv.err_cross_site")))
        return True
    if handler.path.split("?")[0] != PATH:
        return False
    if connectweb.from_phone(handler):
        return False   # the phone's hello, after the gates (server.py)
    serve(web, handler)
    return True


def serve(web, handler):
    if not access.local(handler.headers.get("Host"), handler.client_address[0], headers=handler.headers):
        return handler.send(403, handler.err(handler.not_local("web.srv.err_localhost")))
    asked = parse_qs(urlparse(handler.path).query, keep_blank_values=True).get("nonce") or []
    if len(asked) != 1 or not pagepass.hello_nonce(asked[0]):
        return handler.send(400, handler.err(handler.t("web.srv.err_app_nonce")))
    proof = pagepass.proof(web.state_dir, asked[0], handler.server.server_address[1])
    if not proof:   # the page's start writes the token: a moment before it, nothing to prove with; the code tells the
        # app "starting" from the busy page of a server out of threads (desktop/src/proof.mjs)
        return handler.send(503, json.dumps({"error": handler.t("web.srv.err_app_starting"), "code": "starting"},
                                            ensure_ascii=False, separators=(",", ":")))
    try:
        cfg = web.config()
    except (OSError, ValueError):
        cfg = {}
    lang = web.hub_lang(cfg)
    mine = web.instance_name()
    return handler.send(200, json.dumps({
        "v": 1, "hub": mine or "main",
        "name": str(cfg.get("title") or "").strip() or mine or i18n.tr(lang, "web.hub.default_title"),
        "version": release_now(web.state_dir), "lang": lang,
        "files": f"http://127.0.0.1:{instance.port('files', web.state_dir)}",
        # of the app's releases the hub knows nothing — the app asks GitHub itself
        "desktop_min": desktop.APP_MIN,
        "proof": proof}, ensure_ascii=False, separators=(",", ":")))


def release_now(state_dir):
    """The release this hub runs ("1.12.0"): the code layer's manifest, else the newest release tag in the code; None —
    not known. Kept a minute per state folder: hello is asked without the password and must stay cheap (not the page's
    code(): it runs several git commands and reads CHANGES.md). The phone's hello takes it too (modules/connect/web.py):
    a hub of a layer has no git tags to read."""
    got = _release.get(state_dir)
    if got and got[0] > time.time():
        return got[1]
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        v = str((appwatch.manifest(repo).get("version") if appwatch.layer(repo)
                 else version.release(repo, state_dir)) or "")
    except Exception:  # noqa: BLE001 — an unreadable manifest or git: not known, hello still answers
        v = ""
    v = (v[1:] if v.startswith("v") else v) or None
    _release[state_dir] = (time.time() + 60, v)
    return v


def headers(handler, state_dir):
    """The headers every response of the page carries (end_headers), refusals included: only the page itself may embed
    the page (plugin files under /ext/ live on it — a foreign site cannot slip it under its own click); the desktop
    app's proof of this hub; the page's inline script hashes once send_page named them for this response."""
    handler.send_header("Content-Security-Policy", "frame-ancestors 'self'")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    pagepass.send_proof(handler, state_dir)
    hashes, handler.script_hashes = getattr(handler, "script_hashes", None), None
    if hashes is not None:
        handler.send_header("X-Hub-Script-Hashes", hashes)
