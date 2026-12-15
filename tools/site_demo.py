"""The site demo (spec d3646897): the hub's own page on invented data, recorded by the real core and played back in the
visitor's browser with no server — no API, no hub, nothing sent.

    python3 tools/site_demo.py build [out]          # record the story and write the folder (default: a temporary one)
    python3 tools/site_demo.py serve <out> [port]   # show a built folder on 127.0.0.1:<port> (default 8795), files only

`build` runs stand hubs in temporary folders with an empty HOME (tools/sitedemo/stand.py), a headless Chrome through a
recording proxy, and refuses to write a pack that carries this machine's names or the account pool
(tools/sitedemo/clean.py). Needs node and headless Chrome (modules/testchrome)."""
import functools
import http.server
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def build(out=None, keep=False):
    import json
    from tools.sitedemo import bundle, record, scenes
    out = out or tempfile.mkdtemp(prefix="site-demo-")
    raw = tempfile.mkdtemp(prefix="site-demo-raw-")
    try:
        paths = record.record(raw, scenes.NORA)
        recs = []
        for p in paths:
            with open(p, encoding="utf-8") as f:
                recs.append(json.load(f))
        langs = ("en", "ru")   # the site is English; Russian by /ru/ (the owner's posts, colleagues)
        packs = {(scenes.NORA, lang): bundle.pack(recs, scenes.NORA, lang) for lang in langs}
        bundle.write(out, packs, {lang: recs[0] for lang in langs}, work=recs[0].get("work", ""))
    finally:
        if not keep:
            shutil.rmtree(raw, ignore_errors=True)
    return out


class Files(http.server.SimpleHTTPRequestHandler):
    """The folder as a static host serves it: files only, an unknown address is 404."""
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".mjs": "text/javascript", ".json": "application/json", ".webmanifest": "application/manifest+json",
                      ".svg": "image/svg+xml", ".woff2": "font/woff2"}

    def log_message(self, *a):
        pass

    def end_headers(self):
        # a rebuilt folder is seen at the next load (the names of the demo's own files do not change between builds)
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def serve(out, port=8795):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Files, directory=out))
    print(f"http://127.0.0.1:{srv.server_address[1]}/  ({out})", flush=True)
    srv.serve_forever()


def main(argv):
    if argv[:1] == ["build"]:
        print(build(argv[1] if len(argv) > 1 else None))
    elif argv[:1] == ["serve"] and len(argv) > 1:
        serve(argv[1], int(argv[2]) if len(argv) > 2 else 8795)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
