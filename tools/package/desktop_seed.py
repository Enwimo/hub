"""The first install's seed of the desktop app (Resources/seed, Mac app spec §6 and DMG spec §3, §12.1): the release's
open environment (its code layer inside), checked by its sheet, and seed.json naming it — nothing else.

- What the app never carries (the owner's decision 04.12): Claude Code, Chrome for Testing, ffmpeg and git — the hub
  downloads each from its maker at its first start or first need. By the name of a file or folder (not_ours).
- The code inside must speak the app's contract (GET /api/app/hello with its proof, modules/web/apphello.py): a seed of
  an older release would install a hub whose page the app's window never opens (contract()).
The stdlib only."""
import json
import os
import shutil
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch  # noqa: E402
from build import Refused  # noqa: E402

SEED = "seed"
FLAVOR = "open"   # the hub the app installs: the open build's (06.12), its environment the factory's -open one
# the code of the app's contract inside an environment's archive: its layer is under code-seed/
CONTRACT = "code-seed/modules/web/apphello.py"
# what the app never carries (not_ours), by a file's or folder's name: (what, its folder of an environment —
# runtime/<it>, (names), (beginnings of names)). git by its folder and its programs' names only: npm carries a module
# folder named git (@npmcli/git) that is no git
NOT_OURS = (("Claude Code", "claude", ("claude", "claude.exe", "claude-code"), ("@anthropic-ai",)),
            ("ffmpeg", "ffmpeg", ("ffmpeg", "ffmpeg.exe", "ffprobe", "ffprobe.exe"),
             ("libavcodec.", "libavformat.", "avcodec-", "avformat-")),
            ("Chrome", "chrome", ("chrome", "chrome.exe", "google chrome for testing.app", "chromium.app"),
             ("chrome-mac", "chrome-win", "chrome-linux", "chrome-headless-shell")),
            ("git", "git", ("git.exe", "git-lfs", "git-lfs.exe", "git-credential-manager"), ("git-2.", "mingit-")))
SEED_FILES = ("seed.json", "install.json", "environment.json")


def platform_of(arch):
    return f"mac-{arch}"


def seed_env(src, tag, arch):
    """(archive, its sheet) of the platform's open environment in a factory's output folder (tools/package/factory.py
    --flavor open), checked: its sheet names this platform and tag, and the archive's size and sha256 are the sheet's."""
    plat = platform_of(arch)
    stem = f"agents-hub-{tag}-{FLAVOR}-{plat}"
    archive, sheet_path = os.path.join(src, stem + ".tar.gz"), os.path.join(src, stem + ".json")
    try:
        with open(sheet_path) as f:
            sheet = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused(f"the seed: no environment sheet {sheet_path} ({e})") from None
    named = sheet.get("archive") or {}
    if sheet.get("platform") != plat or sheet.get("tag") != tag or named.get("name") != os.path.basename(archive):
        raise Refused(f"{sheet_path}: not the {plat} environment of {tag}")
    if not os.path.isfile(archive) or os.path.getsize(archive) != named.get("size") or \
            fetch.sha256(archive) != named.get("sha256"):
        raise Refused(f"{archive}: not the archive its sheet names (size or sha256)")
    if not isinstance(sheet.get("runtime"), int):
        raise Refused(f"{sheet_path}: no runtime number")
    return archive, sheet


def not_ours_of(name):
    """(the path of the outermost folder or file of name that is a program the app may not carry, what it is) or None.
    The environment's own licenses/ (at its top) holds texts in folders named after programs: there only a file named
    as a program is one; the hub's own wrapper code-seed/hosts/nested/claude is a script of the code."""
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or "/".join(parts[-4:]) == "code-seed/hosts/nested/claude":
        return None
    low = [p.lower() for p in parts]
    texts = "licenses" in low[:2]
    folder = name.replace("\\", "/").endswith("/")
    for i, p in enumerate(low):
        if texts and (i + 1 < len(low) or folder):
            continue
        what = program_of(p, low[i - 1] if i else None)
        if what:
            return "/".join(parts[:i + 1]), what
    return None


def program_of(part, parent):
    """What program of NOT_OURS a path's part (lower case) is — by its name, its name's beginning, or as the folder
    runtime/<it> of an environment — or None."""
    return next((w for w, own, words, starts in NOT_OURS if part in words or part.startswith(starts)
                 or (parent == "runtime" and part == own)), None)


def not_ours(names):
    """[problem] of the paths of an environment's archive (or of the seed folder) naming a program the app may not carry
    (the owner's decision: Claude Code, Chrome for Testing, ffmpeg and git are never in the app — the hub downloads
    each from its maker at the first start or at the first need). By the name of a file or folder, not its bytes. One
    problem for a folder, not for each file in it."""
    bad, seen = [], set()
    for name in sorted(names):
        got = not_ours_of(name)
        if got and got[0] not in seen:
            seen.add(got[0])
            bad.append(f"{got[0]}: {got[1]} — the app never carries it, the hub downloads it from its maker")
    return bad


def archive_names(env):
    """The paths inside an environment's archive (tar.gz)."""
    try:
        with tarfile.open(env, "r:gz") as tar:   # a folder with "/" at its end (not_ours tells them from files)
            return [m.name.rstrip("/") + "/" if m.isdir() else m.name for m in tar]
    except (OSError, tarfile.TarError) as e:
        raise Refused(f"{env}: cannot be read ({e})") from None


def contract(names):
    """[problem] when the code layer of an environment has no part of the app's contract (CONTRACT): the release is
    older than the app, and the hub it installs would never open in the app's window."""
    # at the environment's top folder exactly: <agents-hub-…>/code-seed/…, never a file of that name deeper in it
    if any(n.replace("\\", "/").lstrip("./").split("/", 1)[1:] == [CONTRACT] for n in names):
        return []
    return [f"its code has no {CONTRACT}: a release older than the app's contract (GET /api/app/hello) — build the "
            "seed from a core release that has it"]


def place(src, dst):
    """A file of the seed: a hard link to the checked one in the cache where the disk allows, else a copy."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def make_seed(work, src, tag, arch):
    """The first install's seed of one platform: a folder with the environment (its layer inside) and seed.json naming
    it by size and sha256 — what `install.sh --seed` takes instead of the network; install.json is the environment's
    entry for that script (one flat object, the form of a releases.json entry: a shell script reads it). An
    environment that carries what the app never carries (not_ours), or of a release without the app's contract, is
    refused. -> (folder, seed.json's document)."""
    folder = os.path.join(work, f"seed-{arch}", SEED)
    shutil.rmtree(os.path.dirname(folder), ignore_errors=True)
    os.makedirs(folder)
    env, sheet = seed_env(src, tag, arch)
    names = archive_names(env)
    bad = not_ours(names) + contract(names)
    if bad:
        raise Refused(f"{os.path.basename(env)}: " + "; ".join(bad[:5]) +
                      (f" (and {len(bad) - 5} more)" if len(bad) > 5 else ""))
    place(env, os.path.join(folder, os.path.basename(env)))
    with open(os.path.join(folder, "environment.json"), "w") as f:
        json.dump(sheet, f, ensure_ascii=False, indent=1)
    doc = {"v": 2, "release": tag, "platform": platform_of(arch), "flavor": FLAVOR,
           "environment": {**sheet["archive"], "runtime": sheet["runtime"], "sheet": "environment.json"}}
    with open(os.path.join(folder, "seed.json"), "w") as f:
        json.dump(doc, f, indent=1)
    with open(os.path.join(folder, "install.json"), "w") as f:
        json.dump({"platform": doc["platform"], "flavor": FLAVOR, "name": sheet["archive"]["name"],
                   "size": sheet["archive"]["size"], "sha256": sheet["archive"]["sha256"],
                   "runtime": sheet["runtime"]}, f)
    return folder, doc


def seed_doc(folder):
    """(seed.json's object, None) or (None, the problem)."""
    try:
        with open(os.path.join(folder, "seed.json")) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"Resources/seed/seed.json: {e}"
    return (doc, None) if isinstance(doc, dict) else (None, "Resources/seed/seed.json: not an object")


def env_problems(folder, env):
    """(the environment's file name or None, [problem]): there, with the size and sha256 seed.json names, nothing of
    not_ours inside, the app's contract in its code."""
    rel = env.get("name") if isinstance(env.get("name"), str) and env.get("name") else None
    path = os.path.join(folder, rel or "?")
    if not rel or "/" in rel or "\\" in rel or rel.startswith(".") or not os.path.isfile(path):
        return None, [f"Resources/seed: no environment ({rel})"]
    if os.path.getsize(path) != env.get("size") or fetch.sha256(path) != env.get("sha256"):
        return rel, [f"Resources/seed/{rel}: not the size and sha256 seed.json names"]
    try:
        names = archive_names(path)
    except Refused as e:
        return rel, [f"Resources/seed/{rel}: {e}"]
    return rel, [f"Resources/seed/{rel}: {b}" for b in not_ours(names) + contract(names)]


def strays(folder, doc, rel):
    """[problem] of what the seed holds beside its own: keys of seed.json, files of the folder."""
    bad = []
    extra = [k for k in doc if k not in ("v", "release", "platform", "flavor", "environment")]
    if extra:
        bad.append(f"Resources/seed/seed.json names {extra}: the seed holds the environment only")
    own = set(SEED_FILES) | ({rel} if rel else set())
    for n in sorted(os.listdir(folder)):
        if n not in own:
            bad.append(f"Resources/seed/{n}: not the seed's — it holds the environment only" +
                       "".join(f" ({b.split(': ', 1)[1]})" for b in not_ours([n])))
    if not os.path.isfile(os.path.join(folder, "environment.json")):
        bad.append("Resources/seed: no environment.json")
    return bad


def install_entry_problems(folder, doc, env):
    """[problem] of install.json: the install script's entry names the same environment seed.json names."""
    try:
        with open(os.path.join(folder, "install.json")) as f:
            flat = json.load(f)
    except (OSError, ValueError) as e:
        return [f"Resources/seed/install.json: {e}"]
    want = [doc.get("platform"), doc.get("flavor"), env.get("name"), env.get("size"), env.get("sha256"),
            env.get("runtime")]
    keys = ("platform", "flavor", "name", "size", "sha256", "runtime")
    if not isinstance(flat, dict) or [flat.get(k) for k in keys] != want:
        return ["Resources/seed/install.json: not the environment seed.json names"]
    return []


def check_seed(res):
    """[problem] of Resources/seed: the environment there with the size and sha256 its seed.json names, of a release
    with the app's contract, and nothing else — no file beside the four of make_seed, nothing of not_ours in the folder
    or inside the environment's archive."""
    folder = os.path.join(res, SEED)
    doc, problem = seed_doc(folder)
    if problem:
        return [problem]
    env = doc.get("environment") if isinstance(doc.get("environment"), dict) else {}
    rel, bad = env_problems(folder, env)
    return bad + strays(folder, doc, rel) + install_entry_problems(folder, doc, env)
