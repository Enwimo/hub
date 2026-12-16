"""The files library: every file of every chat — what a session sent (hub send-file), what the owner or a
group member attached, what a session named by a full path in its words, what it wrote (Write, done) — gathered from
the feed rows, not from raw events. The feed already decides which chat a row is in (a renamed session, an executor's
reply in the chat of whoever gave the task, a schedule job's file in two feeds, a helper's steps under its call), so a
file stands exactly in the chats where the feed shows it, and nothing the feed does not show.

Sources, oldest first:
- each journal archive: its feed parse (<archive>.items.json, core/history.py) gives a small side file once,
  <archive>.library.json — only the file appearances. It records which parse it was made of (inode, size and time of
  the parse, the parse version and language): a parse made again (`hub journal scrub`, a new history version) makes
  the side again. It is written by a separate process (a parse is read whole: hundreds of MB at the peak) under the
  lock archive replacements take (journal.replacing), and checked against the parse once more under it;
- the live journal: parsed by a separate process the first time the library is asked in this page process
  (cache/library-live.json), then every new feed row the page's reader makes (Tail.rows): the page keeps only the
  last rows of a chat (views.TIMELINE_LIMIT), a row it drops later is already here.

An appearance is {session, seq, ts, how, key, path, copy?, caption, by?, name?, mime?}: `key` is the file as the
session knows it (a sent copy and its source are one file), `path` is what the feed row shows. Which of them a
client may open, and how, is not decided here (modules/web/library.py) — this module only knows what the feeds say.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

import platforms
from core import history, journal

SIDE = ".library.json"
LIVE = os.path.join("cache", "library-live.json")
VERSION = 1
ORDER = ("sent", "attached", "member", "linked", "written")   # the strongest label of a file first
CAPTION = 140
HOOK_MAX = 50000   # rows the page's reader handed over since the live parse; beyond — the oldest go (they are archived)
# a full path in words: from "/" or "~", greedy over path characters, ending in the last ".ext" not followed by a word
# character, "/" or "-" — "/tmp/report.v2.pdf." is /tmp/report.v2.pdf, "~/.hub-core/box" is a folder, not "~/.hub"
# (views.file_pattern only says whether a line has one)
PATH = re.compile(r"(?<![\w:/\\.~-])(?:~|/)[^\s`'\"<>|*?()\[\]{},;]+\.[A-Za-z0-9]{1,8}(?![\w/\\-])")
ANY_PATH = re.compile(r"(?<![\w:/\\.~-])(?:~/|/)[^\s`'\"<>|*?()\[\]{},;]*")   # for a caption: folders go too
LABEL = re.compile(r"\[[^\]\n]{0,20}#\d+\]\s*")   # an attachment's label in the words: [Image #1], in any language
# files the library does not gather in one place (they stay openable from the feed)
SECRET = re.compile(r"(?:^|/)(?:\.env(?:\.[^/]*)?|[^/]*\.(?:ejson|pem|key|p12|pfx))$", re.I)
HIDDEN = {"agents.md", "claude.md"}
TYPES = {
    "image": "png jpg jpeg gif webp heic heif avif svg bmp",
    "doc": "md txt pdf html htm doc docx rtf odt pptx key pages log",
    "code": "py js mjs cjs ts tsx jsx sh swift kt go rs rb java c h cpp css json jsonl yml yaml toml xml sql",
    "table": "csv tsv xlsx xls numbers ods",
    "media": "mp3 m4a wav ogg opus flac mp4 mov webm mkv m4v",
}
EXT = {ext: kind for kind, exts in TYPES.items() for ext in exts.split()}


def paths(text):
    """The full paths named in text, in order, each once (as written: "~" is not expanded)."""
    out = []
    for p in PATH.findall(str(text or "")[:200000]):
        if p not in out:
            out.append(p)
    return out


def _clean(line):
    """A line of words without markdown marks, links' addresses and the extra spaces."""
    line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"[`*_>#|]+", " ", line)
    line = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(line.split()))   # "words , more" — where a path was cut out
    line = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", line)
    return line.strip(" -—:;,.")


def _cut(text):
    return text if len(text) <= CAPTION else text[:CAPTION - 1].rstrip() + "…"


def caption_of(text, path):
    """Why the file is there, in the session's words: the sentence that names it, without the path; nothing else in it —
    the line before (a heading, "the comparison is below")."""
    lines = str(text or "").splitlines()
    for i, line in enumerate(lines):
        if path not in line:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if path in sentence:
                said = _clean(ANY_PATH.sub(" ", sentence.replace(path, " ")))
                if len(re.sub(r"\W", "", said)) >= 3:
                    return _cut(said)
        before = next((_clean(x) for x in reversed(lines[:i]) if _clean(x)), "")
        return _cut(before)
    return ""


def first_line(text):
    """The first line of words of a message, without the attachment labels ([Image #1])."""
    for line in str(text or "").splitlines():
        line = _clean(LABEL.sub("", line))
        if line:
            return _cut(line)
    return ""


def kind_of(name, mime=None):
    """The tab of a file: image, doc, code, table, media or other — by extension, an attachment also by its type."""
    ext = os.path.splitext(str(name or ""))[1].lower().lstrip(".")
    if ext in EXT:
        return EXT[ext]
    mime = str(mime or "")
    if mime.startswith("image/"):
        return "image"
    if mime.startswith(("audio/", "video/")):
        return "media"
    return "other"


def skipped(path):
    """Never in the library: secrets' files and the agents' own instructions."""
    p = str(path or "").replace("\\", "/")
    return bool(SECRET.search(p)) or p.rsplit("/", 1)[-1].lower() in HIDDEN


def _base(session, row):
    return {"session": session, "seq": row.get("seq", 0), "ts": row.get("ts", 0)}


def _sent(session, row):
    if not row.get("path"):
        return []
    src = row.get("source")
    app = {**_base(session, row), "how": "sent", "key": src or row["path"], "path": row["path"],
           "caption": _cut(_clean(str(row.get("caption") or ""))), "name": row.get("name")}
    if src:
        app["copy"] = row["path"]
    if row.get("by"):
        app["by"] = row["by"]
    return [app]


def _attached(session, row):
    out, words = [], first_line(row.get("label") or row.get("text"))
    member = row.get("member")
    for a in row.get("attachments") or []:
        if isinstance(a, dict) and a.get("path"):
            app = {**_base(session, row), "how": "member" if member else "attached", "key": a["path"], "path": a["path"],
                   "caption": words, "name": a.get("name"), "mime": a.get("mime")}
            if member:
                app["by"] = str(member.get("name") if isinstance(member, dict) else member)
            out.append(app)
    return out


def _linked(session, row):
    text = str(row.get("text") or "")
    by = row.get("from") if row.get("kind") == "reply" and isinstance(row.get("from"), str) else None
    out = []
    for p in paths(text):
        app = {**_base(session, row), "how": "linked", "key": p, "path": p, "caption": caption_of(text, p)}
        if by:
            app["by"] = by
        out.append(app)
    return out


def _written(session, row):
    if row.get("name") != "Write" or row.get("status") != "done":
        return []
    inp = row.get("input")
    fp = inp.get("file_path") if isinstance(inp, dict) else None
    if not isinstance(fp, str) or not fp:
        return []
    return [{**_base(session, row), "how": "written", "key": fp, "path": fp, "caption": ""}]


def appearances(session, row):
    """The file appearances of one feed row of session's feed (a feed row of the page's reader or of an archive parse)."""
    if not isinstance(row, dict):
        return []
    kind = row.get("kind")
    if kind == "file":
        got = _sent(session, row)
    elif kind == "in" and row.get("attachments"):
        got = _attached(session, row)
    elif kind in ("out", "reply"):
        got = _linked(session, row)
    elif kind == "tool":
        got = _written(session, row)
    else:
        return []
    return [a for a in got if not skipped(a["key"]) and not skipped(a["path"])]


def of_feeds(timelines):
    """Appearances of whole feeds {session: [rows]}."""
    return [a for session, rows in (timelines or {}).items() for row in rows or [] for a in appearances(session, row)]


def ident(app):
    """One appearance in every source (a rotation carry repeats events in the next journal)."""
    return app["session"], app["seq"], app["how"], app["key"]


# --- archive sides ---------------------------------------------------------------------------------------------------

def stamp(archive):
    """What an archive's side is made of: its feed parse as it is on disk now, or None (no parse of this version yet)."""
    try:
        st = os.stat(archive + history.CACHE)
        with open(archive + history.INDEX, encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(index, dict) or index.get("parse", 1) != history.PARSE:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns, index.get("parse"), index.get("lang", "ru")]


def read_side(archive):
    """The archive's appearances from its side, while it is of the parse on disk; otherwise None."""
    try:
        with open(archive + SIDE, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("v") != VERSION or got.get("of") != stamp(archive):
        return None
    apps = got.get("apps")
    return apps if isinstance(apps, list) else None


def _write(path, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    platforms.current.replace(tmp, path)


def build_side(archive):
    """Make the archive's side from its parse (read whole: run by a separate process, main). Published under the lock
    of archive replacements, and only when the parse is still the one read: `hub journal scrub` in between leaves
    nothing stale. -> True when written."""
    was = stamp(archive)
    if was is None:
        return False
    try:
        with open(archive + history.CACHE, encoding="utf-8") as f:
            apps = of_feeds(json.load(f))
    except (OSError, ValueError):
        return False
    with journal.replacing(archive):
        if stamp(archive) != was:
            return False
        _write(archive + SIDE, {"v": VERSION, "of": was, "apps": apps})
    return True


def main(folder, name):
    """A separate process: the side of archive name in folder (Library._build_outside)."""
    build_side(os.path.join(folder, name))


def build_live(state_dir):
    """A separate process: the appearances of the whole live journal as it is now (a full feed parse, as an archive's)
    into cache/library-live.json, with the journal's identity and the size read."""
    path = os.path.join(state_dir, "journal.jsonl")
    ino = journal.identity(path)
    try:
        size = os.path.getsize(path)
    except OSError:
        return
    apps = of_feeds(history.parse(path))
    out = os.path.join(state_dir, LIVE)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _write(out, {"v": VERSION, "ino": ino, "size": size, "apps": apps})


def read_live(state_dir):
    """The live parse's appearances, while it is of the live journal on disk; otherwise None."""
    try:
        with open(os.path.join(state_dir, LIVE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("v") != VERSION:
        return None
    if got.get("ino") != journal.identity(os.path.join(state_dir, "journal.jsonl")):
        return None
    apps = got.get("apps")
    return apps if isinstance(apps, list) else None


# --- the library of a page process -----------------------------------------------------------------------------------

class Library:
    """Every appearance of the state_dir hub: archive sides, the live parse and the rows the page's reader made since.
    Nothing is read until the library is first asked (started()); then sides and the live parse are made in the
    background, one separate process at a time, and what is ready is answered at once (progress tells how much)."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.dir = os.path.join(state_dir, journal.ARCHIVE)
        self.lock = threading.Lock()
        self.sides = {}       # archive name -> its appearances
        self.live = None      # the live parse's appearances (None — not made in this process yet)
        self.hooked = []      # (session, row) handed over by the page's reader: evaluated when asked (a step finishes later)
        self.gen = 0          # grows when what the library holds changes (a side, the live parse, a new row)
        self.wanted = False
        self.running = False
        self.failed = {}      # archive name -> when making its side failed (not again before history.RETRY)

    # the page's reader (core/tail.Tail.rows): every new feed row, cheap — only rows that can carry a file are kept
    def rows(self, produced):
        keep = [(who, row) for who, row in produced
                if row.get("kind") in ("file", "out", "reply") or row.get("kind") == "in" and row.get("attachments")
                or row.get("kind") == "tool" and row.get("name") == "Write"]
        if not keep:
            return
        with self.lock:
            self.hooked += keep
            if len(self.hooked) > HOOK_MAX:
                del self.hooked[:len(self.hooked) - HOOK_MAX]
            self.gen += 1

    def started(self):
        """The first question: from now on sides and the live parse are kept up to date in the background."""
        self.wanted = True
        self.refresh()

    def archives(self):
        return [os.path.basename(p) for p in journal.archives(self.state_dir)]

    def refresh(self):
        """Read the sides that are ready; start the background making of the missing ones."""
        if not self.wanted:
            return
        missing = False
        for name in self.archives():
            if name in self.sides:
                continue
            got = read_side(os.path.join(self.dir, name))
            if got is None:
                missing = True
                continue
            with self.lock:
                self.sides[name] = got
                self.gen += 1
        if self.live is None:
            got = read_live(self.state_dir)
            missing = missing or got is None
            if got is not None:
                with self.lock:
                    self.live = got
                    self.gen += 1
        if missing:
            self._start()

    def progress(self):
        """(archives with their side read, archives) and whether the live part is in."""
        names = self.archives()
        return sum(1 for n in names if n in self.sides), len(names), self.live is not None

    def forget(self, name):
        """The archive's parse was made again (scrub, a history version): its side is read again."""
        with self.lock:
            if self.sides.pop(name, None) is not None:
                self.gen += 1

    def all(self):
        """Every appearance, each once — oldest source first: a live row repeating an archived one is the same."""
        with self.lock:
            sides = [a for name in sorted(self.sides) for a in self.sides[name]]
            live = list(self.live or [])
            hooked = list(self.hooked)
        seen, out = set(), []
        fresh = [a for who, row in hooked for a in appearances(who, row)]
        for a in (*sides, *live, *fresh):
            k = ident(a)
            if k not in seen:
                seen.add(k)
                out.append(a)
        return out

    def _start(self):
        with self.lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        try:
            self._make_live()
            self._make_sides()
        finally:
            with self.lock:
                self.running = False
        self.refresh_ready()

    def refresh_ready(self):
        """After a background pass: read what it made, without starting another pass for what failed."""
        for name in self.archives():
            if name not in self.sides:
                got = read_side(os.path.join(self.dir, name))
                if got is not None:
                    with self.lock:
                        self.sides[name] = got
                        self.gen += 1

    def _run(self, code):
        """A separate process below the hub (it yields CPU); -> why it failed, or None."""
        code = f"import platforms; platforms.current.give_way(); from core import library; {code}"
        try:
            r = subprocess.run(platforms.current.below_hub([sys.executable, "-c", code]), cwd=history.ROOT,
                               env=history._child_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=history.GIVE_UP, **platforms.current.background())
        except subprocess.TimeoutExpired:
            return f"did not finish in {history.GIVE_UP} s"
        except OSError as e:
            return str(e)
        return r.returncode and f"exit code {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-500:]}"

    def _make_live(self):
        if self.live is not None:
            return
        why = self._run(f"library.build_live({self.state_dir!r})")
        got = read_live(self.state_dir)
        if got is not None:
            with self.lock:
                self.live = got
                self.gen += 1
        elif why:
            print(f"files library: the live journal parse failed — {why}", file=sys.stderr, flush=True)

    def _make_sides(self):
        """Each archive without a side: its feed parse first (history makes it, as for scrolling), then the side."""
        folder = os.path.abspath(self.dir)
        for name in self.archives():
            path = os.path.join(self.dir, name)
            if name in self.sides or read_side(path) is not None:
                continue
            if time.time() - self.failed.get(name, 0) < history.RETRY:
                continue
            if stamp(path) is None:   # no parse of this version: history's own process makes it
                why = self._run(f"from core import history as h; h.main({folder!r}, {name!r})")
                if why:
                    self.failed[name] = time.time()
                    continue
            why = self._run(f"library.main({folder!r}, {name!r})")
            got = read_side(path)
            if got is None:
                self.failed[name] = time.time()
                if why:
                    print(f"files library: the side of {name} failed — {why}", file=sys.stderr, flush=True)
                continue
            with self.lock:
                self.sides[name] = got
                self.gen += 1
