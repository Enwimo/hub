"""The recording of the site demo: for each branch of the story a fresh stand (tools/sitedemo/stand.py), the recording
proxy in front of it and a headless Chrome that plays the scenes (tests/e2e/cdp.mjs steps); after the visitor's step of
a scene the stand records what the agents do. Each branch runs the whole story from the start on its own stand: the
branches are independent and the player starts each from the full snapshot of its own recording.

Everything runs with an empty HOME, its own temporary folders and no HUB_* of the machine's hub."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STAND = os.path.join(ROOT, "tools", "sitedemo", "stand.py")
CDP = os.path.join(ROOT, "tests", "e2e", "cdp.mjs")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "dev"))


class Stand:
    """A stand hub in its own process; `tell` sends it a command and waits for its answer."""

    def __init__(self, work, hub, env):
        self.root = os.path.join(work, f"stand-{hub}")
        os.makedirs(self.root, exist_ok=True)
        self.log = open(os.path.join(self.root, "log"), "w", encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, "-I", STAND, self.root, hub, hub], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, env=env, cwd=ROOT)
        first = self.p.stdout.readline()
        if not first.strip().isdigit():
            self.stop()
            with open(os.path.join(self.root, "log"), encoding="utf-8") as f:
                raise SystemExit(f"the stand {hub} did not start: {first!r}\n{f.read()[-2000:]}")
        self.port = int(first)

    def tell(self, **cmd):
        self.p.stdin.write(json.dumps(cmd) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline() or "{}")

    def stop(self):
        try:
            self.p.stdin.close()
            self.p.wait(30)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
        self.log.close()


def stand_env(work):
    """The environment of a stand: an empty HOME, a `claude` program that only exists (the page shows an installed hub)."""
    from readme_demo import clean_env
    home = os.path.join(work, "home")
    os.makedirs(home, exist_ok=True)
    stub = os.path.join(work, "bin", "claude")
    os.makedirs(os.path.dirname(stub), exist_ok=True)
    with open(stub, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho 2.9.0\n")
    os.chmod(stub, 0o755)
    env = clean_env(dict(os.environ), home)
    env.update(HUB_CLAUDE=stub, PYTHONPATH=ROOT, LANG="en_US.UTF-8")
    return env


class Browser:
    """A headless Chrome of its own (its profile in `work`) at the size the scenes are recorded at."""

    def __init__(self, work, lang="en"):
        from modules.testchrome import chrome as testchrome
        from readme_demo import free_port, wait_port
        self.bin = testchrome.find()
        if not self.bin or not shutil.which("node"):
            raise SystemExit(f"node and headless Chrome are needed. {testchrome.INSTALL}")
        self.cdp = free_port()
        root = ["--no-sandbox"] if testchrome.sandbox_blocked() or (hasattr(os, "geteuid") and os.geteuid() == 0) else []
        self.p = subprocess.Popen([self.bin, "--headless=new", *testchrome.NO_AUDIO, *root,
                                   f"--remote-debugging-port={self.cdp}", f"--user-data-dir={os.path.join(work, 'chrome')}",
                                   "--window-size=1280,800", f"--lang={lang}", f"--accept-lang={lang}",
                                   "--disable-component-update", "--disable-background-networking", "--no-first-run",
                                   "--no-default-browser-check", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        wait_port(self.cdp, self.p)

    def steps(self, base, items):
        items = [{**s, "go": base + s["go"].lstrip("/")} if "go" in s else s for s in items]
        r = subprocess.run(["node", CDP, str(self.cdp), json.dumps(items)], capture_output=True, text=True, timeout=180)
        if r.returncode:
            raise SystemExit(f"a scene step failed: {r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return json.loads(r.stdout)

    def stop(self):
        import signal
        try:
            os.killpg(self.p.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, AttributeError):
            self.p.terminate()


def timelines(port, sessions):
    """The whole feed of each session as the stand has it now (the player answers any /api/timeline from these)."""
    import http.client
    out = {}
    for name in sessions:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("GET", f"/api/timeline?session={name}&since=0&epoch=", headers={"Host": f"127.0.0.1:{port}"})
        r = c.getresponse()
        body = r.read().decode("utf-8")
        c.close()
        if r.status == 200:
            out[name] = json.loads(body)
    return out


def localized(port, langs=("ru",)):
    """index.html and the page strings in other languages, as the stand's server renders them for such a browser (the
    story itself stays as recorded)."""
    import http.client
    out = {}
    for lang in langs:
        got = {}
        for path in ("/", "/i18n.json"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "Accept-Language": lang})
            got[path] = c.getresponse().read().decode("utf-8")
            c.close()
        out[lang] = got
    return out


def run_branch(work, hub, plan, settle=2.5):
    """One pass of the story on a fresh stand: `plan` is [(scene, branch key, steps, events)] in order."""
    from tools.sitedemo import proxy, scenes
    os.makedirs(work, exist_ok=True)
    stand = Stand(work, hub, stand_env(work))
    rec = proxy.Recording()
    srv = proxy.start(stand.port, rec)
    browser = Browser(work)
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        for scene, key, steps, events in plan:
            rec.mark(scene, key)
            browser.steps(base, steps)
            if events:
                stand.tell(wait=1.5)   # the page's request reaches the core first (the mailbox), then the agents act
                stand.tell(record=events)
            stand.tell(wait=settle)
            time.sleep(0.5)
            rec.add(timelines=timelines(stand.port, scenes.sessions(hub)))
        rec.add(localized=localized(stand.port))
    finally:
        browser.stop()
        srv.shutdown()
        stand.stop()
    return rec.entries


def plans(scene_list):
    """One pass per combination of branches (the story is short: 3 × 2 passes at most), the first branches first. A
    pass is the whole story, so every later scene is recorded after exactly the answers the visitor gave."""
    import itertools
    names = [s for s, _ in scene_list]
    return [list(zip(names, *zip(*combo))) for combo in itertools.product(*[bs for _, bs in scene_list])]


def record(out, hub="nora", keep=False):
    """Record every pass of the story into `out` (recording-<n>.json); returns the paths."""
    from tools.sitedemo import scenes
    work = tempfile.mkdtemp(prefix="site-demo-rec-")
    paths = []
    try:
        for n, plan in enumerate(plans(scenes.scenes())):
            where = os.path.join(work, f"pass-{n}")
            entries = run_branch(where, hub, plan)
            path = os.path.join(out, f"recording-{hub}-{n}.json")
            with open(path, "w", encoding="utf-8") as f:   # work: the stand's folders, which clean.py takes out
                json.dump({"plan": [[s, k] for s, k, _, _ in plan], "entries": entries, "work": where}, f,
                          ensure_ascii=False)
            paths.append(path)
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
    return paths
