"""A stand hub of the site demo: one process — the core (core.daemon.Hub over a host whose sessions are only names), its
page server and, when a relay is named, its bus transport. It prints the page's port, then reads commands from stdin,
one JSON per line, until stdin closes:

    {"record": [[kind, session, data], …]}   events into the core (the story of a scene; recorded as the owner's hub would)
    {"wait": seconds}                         let the core and the transport work that long

Its folders, HOME and settings are the ones it is started with (record.py gives it an empty temporary root), so nothing
of the machine's hub reaches it.

    python3 tools/sitedemo/stand.py <root> <label> <hub>"""
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Host:
    """Every host call answers; the processes are only names (the demo's sessions never run a model)."""

    def __init__(self):
        self.calls = []

    def alive(self, name):
        return True

    def liaison_settings(self):
        return "liaison-settings.json"

    def __getattr__(self, do):
        def call(name, **kw):
            self.calls.append((do, name, kw))
            return {"spawn": "spawned", "type": "sent"}.get(do, "ok")
        return call


def folders(root):
    state, config = os.path.join(root, "state"), os.path.join(root, "config")
    os.makedirs(state, exist_ok=True)
    os.makedirs(config, exist_ok=True)
    os.environ.update(HUB_STATE_DIR=state, HUB_CONFIG_DIR=config, HUB_CONTACTS=os.path.join(config, "contacts.json"),
                      HUB_CONFIG=os.path.join(config, "hub.json"))
    return state, config


def settings(config, hub):
    """hub.json of the stand: the hub's title and the page as a fresh install shows it (no plugins of the machine)."""
    path = os.path.join(config, "hub.json")
    if not os.path.exists(path):
        from tools.sitedemo import scenes
        with open(path, "w", encoding="utf-8") as f:
            json.dump(scenes.config(hub), f, indent=1, ensure_ascii=False)


class Stand:
    def __init__(self, root, label, hub):
        sys.path.insert(0, ROOT)
        from core.daemon import Hub
        from modules.web.server import Web
        from tools.sitedemo import scenes
        self.state, self.config = folders(root)
        settings(self.config, hub)
        self.lock = threading.Lock()   # the core is one: the page's requests come through the mailbox, the story here
        self.hub = Hub(self.state, Host())
        self.record(scenes.seed(hub, label))
        self.web = Web(self.state)
        self.web.bus.config_dir = self.config
        self.web.bus.idle = lambda: time.sleep(0.2)
        self.server = self.web.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self.web.tail.run, args=(self.web.stop,), daemon=True).start()

    def next_message(self, session):
        """The id of the oldest message to `session` its turn has not taken yet (a real session's hook names it in its
        turn; the story only says "the next one")."""
        waiting = [m for m in (self.hub.state.get("messages") or {}).values()
                   if m.get("session") == session and m.get("state") not in ("delivered", "failed")]
        waiting.sort(key=lambda m: int(str(m.get("id", "m0"))[1:] or 0))
        return waiting[0]["id"] if waiting else None

    def record(self, events):
        with self.lock:
            for kind, session, data in events:
                if kind == "turn.started" and data.get("marker") == "@next":
                    data = {**data, "marker": self.next_message(session)}
                    if not data["marker"]:
                        data.pop("marker")
                self.hub.record(kind, session, data)

    def step(self):
        from core import busd
        with self.lock:
            self.hub.ingest()
            busd.tick(self.hub)
            busd.write_view(self.hub)

    def command(self, line):
        cmd = json.loads(line)
        if "record" in cmd:
            self.record(cmd["record"])
        if "wait" in cmd:
            end = time.time() + float(cmd["wait"])
            while time.time() < end:
                self.step()
                time.sleep(0.2)
        print(json.dumps({"done": True}), flush=True)

    def run(self):
        print(self.server.server_address[1], flush=True)
        stop = threading.Event()
        queue = []

        def read():
            for line in sys.stdin:
                if line.strip():
                    queue.append(line)
            stop.set()
        threading.Thread(target=read, daemon=True).start()
        while not stop.is_set() or queue:
            try:
                while queue:
                    self.command(queue.pop(0))
                self.step()
            except Exception as e:  # noqa: BLE001 — the stand keeps going; the recording shows what the page saw
                print(f"stand: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            stop.wait(0.3)
        self.web.stop.set()
        self.server.shutdown()


if __name__ == "__main__":
    Stand(sys.argv[1], sys.argv[2], sys.argv[3]).run()
