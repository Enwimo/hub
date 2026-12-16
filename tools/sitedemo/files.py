"""The "Files" of a hub in the site demo (modules/files): the recording of its page and the pack the demo plays it from.

"Files" is a process of its own on its own address: the hub page links to it (`/open?path=…` of a step's file, `/#/<root>/
<path>` of a path in a message). In the demo it is a folder of its own, served on an address of its own (the next port
of the show, or the address the build is given), and its player (web/files-player.js) answers what the page asks —
folders, files, comments — from the recording; nothing goes to any server.

The recording: the page walked in the browser (what it asks on its own: themes, strings) and then every folder and file of
the roots asked as the page asks them, so the visitor may open any of them."""
import http.client
import json
import os
import urllib.parse

KEPT = ("/raw", "/open")   # besides /api/ and /i18n.json: the pictures and the links of "Files"
PICTURE = (".svg",)   # the pictures the player shows (a text answer, as recorded)


def until(words, ms=15000):
    return {"until": f"document.body.innerText.includes({json.dumps(words)})", "ms": ms}


def steps(hub, work):
    """The browser's walk: the file with the comment thread from a path of a message, a step's file through /open, the
    roots, a picture."""
    from tools.sitedemo import scenes
    c = scenes.FILES[hub]["comment"]
    shop = os.path.join(work, "shop-web", "src", "checkout", "Summary.tsx")
    return [{"go": f"/#/{c['root']}/{c['path']}?session={c['session']}&theme=system", "look": None},
            until("Launch plan"), until(c["text"][:30]), {"sleep": 1500},
            {"go": f"/open?path={urllib.parse.quote(shop, safe='')}&session=web&theme=system", "look": None},
            until("useCart"), {"sleep": 1500},
            {"go": "/#/", "look": None}, until("shop-web"), {"sleep": 1000},
            {"go": f"/#/{c['root']}/plans/checkout-flow.svg", "look": None}, {"sleep": 2000}]


def get(base, path):
    u = urllib.parse.urlsplit(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
    try:
        c.request("GET", path, headers={"Host": f"{u.hostname}:{u.port}"})
        r = c.getresponse()
        body = r.read().decode("utf-8", "replace")
        return r.status, (json.loads(body) if "json" in (r.getheader("Content-Type") or "") else body)
    finally:
        c.close()


def q(**kw):
    """A query as the page writes it (encodeURIComponent: a "/" in a path is %2F)."""
    return "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in kw.items())


def everything(base, rec):
    """Every folder and file of the roots asked through the recording proxy at `base`, as the page asks them."""
    get(base, "/api/themes")
    status, roots = get(base, "/api/roots")
    for root in roots if status == 200 else []:
        todo = [""]
        while todo:
            path = todo.pop()
            status, got = get(base, f"/api/list?{q(root=root['name'], path=path)}")
            for e in got.get("entries", []) if status == 200 else []:
                rel = f"{path}/{e['name']}" if path else e["name"]
                if e["dir"]:
                    todo.append(rel)
                    continue
                for what in ("read", "stat", "comments"):
                    get(base, f"/api/{what}?{q(root=root['name'], path=rel)}")
                get(base, f"/api/sessions?{q(path=os.path.join(root['path'], rel))}")
                if rel.endswith(PICTURE):
                    get(base, f"/raw?{q(root=root['name'], path=rel)}")


def pack(recording, lang, work):
    """The pack of "Files" in a language: its strings, its answers (cleaned), the roots and the sessions' folders the
    player resolves /open by, the time of the recording."""
    from tools.sitedemo import bundle, clean
    got = recording["files"]
    entries = got["entries"]
    http = {}
    for e in entries:
        bare = e.get("path", "").split("?")[0]
        if not bare or bare in ("/", "/index.html", "/i18n.json") or bare.startswith("/open"):
            continue
        key = clean.text(norm(e["path"]), work)   # decoded first: a folder of the stand in a query is %2F-encoded
        http[key] = [e["status"], e["type"], bundle.answer(e["resp"], work)]
    strings = got["localized"][lang]["/i18n.json"] if lang in got["localized"] else None
    i18n = clean.strings(json.loads(clean.text(strings, work))) if strings else {}
    roots = json.loads(http.get(norm("/api/roots"), [0, "", "[]"])[2])
    out = {"lang": lang, "i18n": i18n, "http": http, "roots": {r["name"]: r["path"] for r in roots},
           "at": got["at"], "refusal": bundle.words(lang).get("sitedemo.refusal")}
    bad = clean.check(clean.pack_text(out))
    if bad:
        raise SystemExit("the demo's Files carry what they may not, not writing them:\n  " + "\n  ".join(bad[:20]))
    return out


def recorded(recordings):
    """The recording of "Files" among a hub's passes (the first pass records it), or None."""
    for rec in recordings:
        for e in rec["entries"]:
            if "files" in e:
                return {"files": e["files"], "work": rec.get("work", "")}
    return None


def write(out, recording, langs, origins=None):
    """<out>/files: the folder of the second address — the page of "Files" in each language (English at the root, another
    under its tag), /open/ (the address of a step's file: the player takes it to its file), the page's own files and the
    packs. `origins` {"hub": …, "files": …}: the two addresses when the show has them (else the files are the next port
    of the hub's)."""
    import shutil
    from tools.sitedemo import bundle
    root = os.path.join(out, "files")
    skip = shutil.ignore_patterns(".*", "__pycache__", "index.html")
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    shutil.copytree(os.path.join(here, "modules", "files", "static"), os.path.join(root, "static"), ignore=skip,
                    dirs_exist_ok=True)
    shutil.copytree(bundle.STATIC, os.path.join(root, "web"), ignore=skip, dirs_exist_ok=True)
    shutil.copytree(bundle.VENDOR, os.path.join(root, "vendor"), ignore=skip, dirs_exist_ok=True)
    shutil.copy(os.path.join(here, "modules", "web", "favicon.svg"), os.path.join(root, "favicon.svg"))
    os.makedirs(os.path.join(root, "demo"), exist_ok=True)
    shutil.copy(os.path.join(bundle.WEB, "files-player.js"), os.path.join(root, "demo", "files-player.js"))
    work = recording["work"]
    for lang in langs:
        p = {**pack(recording, lang, work), "langs": list(langs), **({"origins": origins} if origins else {})}
        with open(os.path.join(root, "demo", f"files-{lang}.js"), "w", encoding="utf-8") as f:
            f.write("window.__demoFiles = " + json.dumps(p, ensure_ascii=False, separators=(",", ":")) + ";\n")
        html = recording["files"]["localized"][lang]["/"]
        page = bundle.page({"entries": [{"path": "/", "localized": {lang: {"/": html}}}] if lang != "en" else
                            [{"path": "/", "resp": html}]},
                           [f"/demo/files-{lang}.js", "/demo/files-player.js"], work, lang)
        for where in ([root, os.path.join(root, "open")] if lang == "en" else [os.path.join(root, lang)]):
            os.makedirs(where, exist_ok=True)
            with open(os.path.join(where, "index.html"), "w", encoding="utf-8") as f:
                f.write(page)
    return root


def norm(path):
    """An address as the player looks it up: the path and its query decoded and sorted (the page and the walk may encode
    a name differently)."""
    u = urllib.parse.urlsplit(path)
    return u.path + "?" + "&".join(f"{k}={v}" for k, v in sorted(urllib.parse.parse_qsl(u.query, keep_blank_values=True)))
