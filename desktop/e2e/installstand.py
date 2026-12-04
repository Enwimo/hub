"""The install stand of the app's e2e (install.e2e.mjs): the delivery server (deliver/server.py) on a free port of
127.0.0.1 with one release — a stand-in environment for every build, whose install.py plays setup.py: it writes the
course for the app (HUB_INSTALL_PROGRESS), then the hub's state folder with the page's token of the e2e's stand-in hub
(STUB_TOKEN), then the hub's first downloads (Claude Code and Chrome, their bytes), and records what it got (STUB_OUT).
Its switches, files the e2e makes: STUB_HOLD — it waits while that file is there (the screen can be looked at);
STUB_FAIL_ONCE — it fails once, with words, and removes the file; STUB_FETCH_HOLD — it waits in the middle of the
downloads while that file is there; STUB_OFFLINE_ONCE — the downloads fail once for the network (exit 6, the hub
installed), and it removes the file; STUB_GIT_OFFLINE_ONCE — git (the environment's install.py) finds no network
once: exit 1, nothing of the hub installed.

    python3 installstand.py     prints {"url", "key", "seeds"} on one line, serves until its stdin closes
                                (seeds: a folder of an app's Resources/seed for every build, <seeds>/<build>)

Nothing of it reaches a live hub: the e2e runs the app with a temporary HOME, and the delivery server keeps its data in a
temporary folder of its own."""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
READ, WRITE = "read-key-of-the-app-e2e", "write-key-of-the-app-e2e"
BUILDS = ("mac-arm64", "mac-x64", "linux-x64", "linux-arm64")

INSTALL_PY = r'''import json, os, sys, time
course = os.environ.get("HUB_INSTALL_PROGRESS")
def say(**o):
    if course:
        with open(course, "a") as f:
            f.write(json.dumps(o) + "\n")
argv = sys.argv[1:]
with open(os.environ["STUB_OUT"], "a") as f:
    f.write(json.dumps({"argv": argv, "app": os.environ.get("HUB_INSTALL_APP"), "state": os.environ.get("HUB_STATE_DIR"),
                        "seed": os.environ.get("HUB_INSTALL_SEED")}) + "\n")
# the environment's own install.py: git from its builder's release (tools/package/install.py Course)
say(step="git", done=0, total=65000000)
git_off = os.environ.get("STUB_GIT_OFFLINE_ONCE")
if git_off and os.path.exists(git_off):
    os.remove(git_off)
    say(fail="the environment is not ready (OSError): <urlopen error [Errno 8] nodename nor servname provided>",
        log=os.environ.get("HUB_INSTALL_LOG") or "", offline=True)
    sys.exit(1)
say(step="git", done=65000000, total=65000000)
say(step="git", ok=True)
say(step="code")
hold = os.environ.get("STUB_HOLD")
end = time.time() + 60
while hold and os.path.exists(hold) and time.time() < end:
    time.sleep(0.1)
once = os.environ.get("STUB_FAIL_ONCE")
if once and os.path.exists(once):
    os.remove(once)
    say(fail="the stand's setup said no", log=os.environ.get("HUB_INSTALL_LOG") or "")
    sys.exit(1)
say(step="code", ok=True)
say(step="service")
inst = argv[argv.index("--instance") + 1] if "--instance" in argv else None
home = os.path.expanduser("~")
state = os.environ.get("HUB_STATE_DIR") or os.path.join(home, f".hub-{inst}" if inst else ".hub-core")
os.makedirs(state, exist_ok=True)
if inst:   # an instance is its registry file, with the ports the e2e's stand-in hub listens on (STUB_PORTS "web,files")
    web, files = (int(p) for p in os.environ["STUB_PORTS"].split(","))
    reg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "agents-hub", "hubs")
    os.makedirs(reg, exist_ok=True)
    with open(os.path.join(reg, inst + ".json"), "w") as f:
        json.dump({"name": inst, "state": state, "ports": {"web": web, "files": files}}, f)
fd = os.open(os.path.join(state, "page-local"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump({"token": os.environ["STUB_TOKEN"]}, f)
with open(os.path.join(state, "hub-up.json"), "w") as f:   # what the started service writes: a hub lives here
    json.dump({"pid": os.getpid()}, f)
say(step="service", ok=True)
say(step="start")
time.sleep(0.2)
say(step="start", ok=True)
# the hub's first downloads (setup.py fetch_programs): Claude Code and Chrome side by side
say(step="claude")
say(step="chrome")
say(step="claude", done=0, total=400000000)
say(step="chrome", done=0, total=200000000)
fetching = os.environ.get("STUB_FETCH_HOLD")
time.sleep(1.2 if fetching else 0.1)
say(step="claude", done=100000000, total=400000000)
say(step="chrome", done=50000000, total=200000000)
end = time.time() + 60
while fetching and os.path.exists(fetching) and time.time() < end:
    time.sleep(0.1)
offline = os.environ.get("STUB_OFFLINE_ONCE")
if offline and os.path.exists(offline):
    os.remove(offline)
    say(fail="Claude Code, Chrome did not download: there is no network.", log=os.environ.get("HUB_INSTALL_LOG") or "",
        offline=True)
    sys.exit(6)
say(step="chrome", done=200000000, total=200000000)
say(step="chrome", ok=True)
say(step="claude", ok=True)
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(top):
    buf = io.BytesIO()
    py = f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'.encode()

    def add(t, name, data=b"", mode=0o644, kind=None, link=None):
        ti = tarfile.TarInfo(f"{top}/{name}" if name else top)
        ti.mtime, ti.mode = 1, mode
        if kind == "dir":
            ti.type = tarfile.DIRTYPE
            t.addfile(ti)
        elif kind == "sym":
            ti.type, ti.linkname = tarfile.SYMTYPE, link
            t.addfile(ti)
        else:
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        add(t, "", kind="dir", mode=0o755)
        for d in ("runtime", "runtime/python", "runtime/python/bin", "runtime/python/lib"):
            add(t, d, kind="dir", mode=0o755)
        add(t, "runtime/python/bin/python-wrapper", py, 0o755)
        add(t, "runtime/python/bin/python3", kind="sym", link="python-wrapper")
        add(t, "install.py", INSTALL_PY.encode())
        add(t, "paths.json", b"{}")
    return buf.getvalue()


def call(url, method, path, data=None, headers=None):
    req = urllib.request.Request(url + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {WRITE}", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, dict(e.headers), e.read()


def main():
    spec = importlib.util.spec_from_file_location("deliver_server_e2e", os.path.join(ROOT, "deliver", "server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    data = tempfile.mkdtemp(prefix="hub-app-deliver-")
    srv = mod.make(data, "127.0.0.1", 0, read=[sha(READ.encode())], write=[sha(WRITE.encode())], say=lambda *a: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    doc = {"channels": {}, "runtime": {"current": 1, "shells": {}}}
    seeds = os.path.join(data, "seeds")   # an app's Resources/seed for every build: install.json and the archive
    for build in BUILDS:
        arc = archive(f"agents-hub-v9.9.9-{build}")
        name = f"agents-hub-v9.9.9-{build}.tar.gz"
        st = call(url, "PUT", f"/v1/app/{name}?offset=0&size={len(arc)}&sha256={sha(arc)}", arc)[0]
        assert st in (200, 201), st
        doc["runtime"]["shells"][build] = {"url": f"/v1/app/{name}", "sha256": sha(arc), "size": len(arc), "runtime": 1}
        seed = os.path.join(seeds, build)
        os.makedirs(seed)
        with open(os.path.join(seed, name), "wb") as f:
            f.write(arc)
        with open(os.path.join(seed, "install.json"), "w") as f:
            json.dump({"platform": build, "flavor": "team", **doc["runtime"]["shells"][build], "name": name}, f)
        with open(os.path.join(seed, "seed.json"), "w") as f:
            json.dump({"v": 1, "platform": build, "flavor": "team"}, f)
    assert call(url, "PUT", "/v1/releases.json", json.dumps(doc).encode(), {"If-None-Match": "*"})[0] == 200
    print(json.dumps({"url": url, "key": READ, "seeds": seeds}), flush=True)
    try:
        sys.stdin.read()   # until the e2e closes it
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    main()
