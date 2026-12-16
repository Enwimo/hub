"""What the site demo may not carry (spec d3646897 §3.3, §3.4), taken out of the recording before it becomes a pack:

- the account pool: the owner keeps it out of the demo whole — the `pool` field of the engines, the pool's own sections
  of the snapshot and every page string about it;
- the stand's own places: its temporary folders and its local addresses;
- this machine's names (the OS user, the host, the live hub's name, the git name) and the forms publishing refuses —
  the same check as the README shots (tools/dev/readme_demo.py); anything found stops the build."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "dev"))

POOL = re.compile(r"(?<![a-z])pool|free account|spare account", re.I)
SECTIONS = ("accounts", "account", "codex_pool")   # the pool's own sections of the snapshot (null in a build without it)
LOCAL = re.compile(r"https?://(?:127\.0\.0\.1|localhost)(?::\d+)?")
HOME = "/home/x/hub"
STORY = "/work"
PRODUCT = {"hub-core"}


CLAUSE = re.compile(r"(?<=[.;:,])\s+")


def scrub(s):
    """A text without its clauses about the pool (a hint that also names the pool keeps the rest of what it says)."""
    if not POOL.search(s):
        return s
    kept = [c for c in CLAUSE.split(s) if not POOL.search(c)]
    return " ".join(kept).rstrip(",;: ")


def deep(value):
    """Every text inside a value scrubbed; keys named after the pool dropped."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [deep(v) for v in value]
    if isinstance(value, dict):
        return {k: deep(v) for k, v in value.items() if not POOL.search(k)}
    return value


def strings(catalog):
    """The page strings without the pool: its own strings go (the key names it), others lose the clause about it."""
    out = {}
    for k, v in catalog.items():
        if POOL.search(k):
            continue
        v = deep(v)
        if v != "":
            out[k] = v
    return out


def snapshot(section_map):
    """A snapshot or a patch without the pool: no pool sections, no `pool` fields, no words about it."""
    return deep({k: (None if k in SECTIONS else v) for k, v in section_map.items()})


def real_home():
    """The user's own home, whatever the environment says (a test run gives HOME a temporary folder)."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, AttributeError):
        return os.path.expanduser("~")


def text(s, work):
    """A recorded text with the stand's places replaced: its folders by a neutral path, its addresses by none, and the
    machine's own home (the programs a stand names: its Python, a package tool) by a neutral one."""
    if work:
        # the story's folders (/work/<name>: tools/sitedemo/stand.py projects) first, then the rest of the stand's
        for w in {work, os.path.realpath(work)}:
            s = re.sub(re.escape(w) + r"/[^/\"]+/stand-[^/\"]+/work(?![\w.-])", STORY, s)
        s = s.replace(work, HOME).replace(os.path.realpath(work), HOME)
    # the longest first: the tree inside the home, the interpreter's folder, then the home itself
    for real, neutral in ((ROOT, "/opt/hub"), (os.path.dirname(os.path.dirname(sys.executable)), "/usr"),
                          (real_home(), "/home/x"), (os.path.expanduser("~"), "/home/x")):
        if len(real) > 1:
            s = s.replace(real, neutral)
    return LOCAL.sub("", s)


def check(blob):
    """The names of this machine and the forms publishing refuses, found in the pack's text; [] — clean."""
    from readme_demo import FLEET_WORDS, forbidden, live_names
    # the product's own folder names (`~/.hub-core`, `~/.config/hub-core` in the page's help texts) are not a name of
    # this machine even when its hub is called so
    names = {n for n in live_names() if n and len(n) > 2 and n.lower() not in FLEET_WORDS | PRODUCT}
    found = forbidden(blob, names)
    if POOL.search(blob):
        found.append(f"the account pool: {POOL.search(blob).group(0)!r}")
    return found


def pack_text(pack):
    return json.dumps(pack, ensure_ascii=False)
