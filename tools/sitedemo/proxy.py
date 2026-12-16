"""The recording proxy of the site demo: the browser talks to it, it forwards to a stand's page server and keeps what the
page asked and got — every /api request with its answer, /i18n.json, index.html, and each message of the stream with
its time and the scene it came in.

The stream is asked without deltas (/api/stream, not ?delta=2): each message then carries its changed sections whole,
so the player can fold them into a full snapshot at any point — a branch of the story or a reconnect starts from that
snapshot, not from a patch that only fits one connection's history."""
import http.client
import http.server
import json
import threading
import time

KEPT = ("/api/", "/i18n.json")


def kept(path, more=()):
    bare = path.split("?")[0]
    return bare in ("/", "/index.html", "/manifest.webmanifest") or bare.startswith(KEPT + tuple(more))


class Recording:
    """What the page got, by scene; shared by the proxy's threads. `more`: other addresses of the server it keeps (the
    pictures and the links of "Files")."""

    def __init__(self, more=()):
        self.more = tuple(more)
        self.lock = threading.Lock()
        self.entries = []
        self.scene, self.branch, self.t0 = "load", "", time.time()
        self.upstream = None   # the page server's port when it moved (the hub restarted)

    def mark(self, scene, branch=""):
        with self.lock:
            self.scene, self.branch, self.t0 = scene, branch, time.time()

    def add(self, **entry):
        with self.lock:
            now = time.time()
            self.entries.append({"scene": self.scene, "branch": self.branch, "t": round(now - self.t0, 3),
                                 "at": round(now, 3), **entry})


def handler(upstream, rec):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def forward(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else None
            path = self.path
            stream = path.split("?")[0] == "/api/stream"
            if stream:
                path = "/api/stream"   # whole sections, not deltas (see the module's docstring)
            heads = {k: v for k, v in self.headers.items() if k.lower() not in ("accept-encoding", "connection")}
            c = http.client.HTTPConnection("127.0.0.1", rec.upstream or upstream, timeout=600)   # a restarted hub: its new port
            try:
                c.request(self.command, path, body, heads)
                r = c.getresponse()
            except OSError:   # the hub is away (restarting): the page gets what a hub that is down gives
                self.send_error(502)
                return
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            if stream:
                return self.relay_stream(r, c)
            data = r.read()
            c.close()
            self.wfile.write(data)
            if kept(self.path, rec.more):
                rec.add(method=self.command, path=self.path, body=(body or b"").decode("utf-8", "replace"),
                        status=r.status, type=r.getheader("Content-Type") or "", resp=data.decode("utf-8", "replace"),
                        **({"location": r.getheader("Location")} if r.getheader("Location") else {}))

        def relay_stream(self, r, c):
            conn = id(self)
            buf, event = [], "message"
            try:
                while True:
                    line = r.readline()
                    if not line:
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
                    text = line.decode("utf-8", "replace").rstrip("\r\n")
                    if text.startswith("data:"):
                        buf.append(text[5:].lstrip(" "))
                    elif text.startswith("event:"):
                        event = text[6:].strip()
                    elif not text and buf:
                        rec.add(stream="\n".join(buf), event=event, conn=conn)
                        buf, event = [], "message"
            except OSError:
                pass   # the page closed the stream (a reload, the next scene)
            finally:
                c.close()

        do_GET = do_POST = do_PUT = do_DELETE = forward

    return Handler


def start(upstream, rec):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler(upstream, rec))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def dump(rec, path):
    with rec.lock, open(path, "w", encoding="utf-8") as f:
        json.dump(rec.entries, f, ensure_ascii=False)
