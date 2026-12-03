"""The desktop app's build (desktop/README.md): Hub.app for macOS from desktop/, signed from the inside out, the .dmg
people open and the zip its update reads, each checked, and a sheet of what was made. It builds only: sending is
`upload.py <server> desktop`, on the owner's word.

  python3 tools/package/desktop.py --out DIR [--arch arm64,x64] [--flavor team|open] [--mode release|e2e]
        [--sign adhoc|developer-id] [--signing FILE] [--version V] [--cache DIR] [--no-dmg] [--no-notarize]
        [--assemble-only]
  python3 tools/package/desktop.py check <Hub.app> [--flavor …] [--mode …] [--sign …] [--signing FILE] [--version V]

For each processor of --arch (both by default: no universal app, it would be twice the size), on the first failure
the build stops and says why:
1. a staged copy of desktop/ (package.json, its lock, src/, build/) with the app.* texts of the core's catalogs
   (i18n/<lang>.json — what the app shows), then `npm ci --ignore-scripts`: every package as the lock pins it, no
   install script runs;
2. Electron's zip for macOS, its sha256 from the checksums of the locked `electron` package: nothing unchecked goes in;
3. Hub.app by desktop/build/package.mjs (@electron/packager, no signing): app.asar with its integrity in Info.plist,
   the icons8-hub: scheme, the microphone's reason (InfoPlist.strings of each language that has it), macOS 13.5+;
   then the fuses of desktop/build/fuses.mjs;
4. the signature from the inside out — every program and library, each framework and helper, the app last: ad hoc
   (`-`), or the Developer ID of the signing settings with the hardened runtime, a secure timestamp and the
   entitlements of build/fuses.mjs (SIGNED_WITH; an entitlement off that list stops the release);
5. with the Developer ID: notarization (notarytool with the App Store Connect key of the settings, waiting for its
   answer — a refusal stops the release, Apple's log beside the sheet) and the ticket stapled to the app;
6. the update's zip (ditto, the form Squirrel.Mac takes) and the .dmg (dmgbuild, the wheels macapp.py pins): the app,
   a link to Applications, the picture; with the Developer ID the .dmg is signed, notarized and stapled too;
7. the checks (also `check <Hub.app>`): codesign --verify --deep --strict, the fuses read back, the entitlements of
   every program, Info.plist, app.asar against its integrity, the signature's kind and Team ID, Gatekeeper and the
   ticket of a notarized app, a copy taken out of the .dmg keeps its signature, the sizes within
   desktop/build/budget.json.
In <out>: Hub-<version>[-open]-mac-<arch>.zip and .dmg, and desktop-<version>[-open].json — the sheet: Electron,
Chromium and Node, sizes and sha256, the fuses, the entitlements, the signature, the notarization's ids.

The app carries the line's own install.sh of this release (Contents/Resources/install/; the setup screen runs it) and
the core's files its screens show (desktop/src/ui.mjs CORE_FILES, inside app.asar). The team's install.sh gets the
delivery server and the build key written in (--deliver-url, --deliver-key: a 0600 file), the open one its pages
(--pages); without them the script stays unbound — it says it names no server — and such an app goes only to a stand:
a Developer ID build is refused without them.

The signing settings (--signing, ~/.config/hub-core/sign-mac.json by default; never in a repository):
  {"identity": "Developer ID Application: <name> (<TEAM>)", "team": "<TEAM>",
   "p12": "<file>", "p12_password_file": "<file, 0600>",   the certificate with its key, imported into a keychain of
                                                            this build alone, deleted after it (without them the
                                                            identity is looked up in the account's keychains)
   "notary": {"key": "<AuthKey_….p8, 0600>", "key_id": "<id>", "issuer": "<uuid>"}}
--sign developer-id without them is refused before anything is built, naming what is missing (code 2): ad hoc builds
need none. --no-notarize leaves out step 5 (a trial of the signature; such an app is never sent).
--assemble-only: steps 1–3 and the checks that need no Mac, on any OS (the tests) — nothing anyone gets.
Only a Mac builds the app itself: codesign, ditto, hdiutil, sips, iconutil, xcrun. A program of the bundle under the
hardened runtime is signed so with the Developer ID only: an ad hoc signature has no Team ID, and the runtime's library
validation would refuse to load the app's own frameworks.
Codes: 0 — built and checked, 1 — refused (the reason is printed), 2 — wrong input or no signing settings. The stdlib
only."""
import argparse
import datetime
import hashlib
import json
import os
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DESKTOP = os.path.join(REPO, "desktop")
sys.path.insert(0, HERE)
import fetch  # noqa: E402
import macapp  # noqa: E402 — the pinned dmgbuild, Mach-O detection, the icon of deploy/mac/app.py
from build import Refused, tree  # noqa: E402

NAME = "Hub"
IDS = {"team": "com.icons8.hub.desktop", "open": "com.icons8.hub.app"}
ARCHES = ("arm64", "x64")
SIGNING = os.path.join("~", ".config", "hub-core", "sign-mac.json")
BUDGET = os.path.join(DESKTOP, "build", "budget.json")
# numbers only: macOS and Squirrel.Mac compare CFBundleVersion, which takes no pre-release mark (1.0.0-beta.1 and
# 1.0.0-beta.2 would be one version to them)
VERSION = re.compile(r"\d+\.\d+\.\d+")
LANG = re.compile(r"[a-z]{2}(-[A-Z]{2})?")
MAX_ZIP = 400 << 20          # Electron's zip for one processor is ≈ 120 MB
NODE_MIN = (22, 12)          # @electron/packager's own minimum
MIC = "app.plist.microphone"
WINDOW = (720, 480)
ICONS = {NAME + ".app": (180, 150), "Applications": (540, 150)}
NOTARY_WAIT = "2h"
# the system's LibreSSL: it reads a .p12 that Keychain Access exports and writes one `security import` takes (an
# OpenSSL 3 from Homebrew, first on a PATH, does neither without -legacy)
OPENSSL = "/usr/bin/openssl"


class Stop(Exception):
    """Wrong input or no signing settings: code 2, nothing built."""


# --- small helpers

def run(cmd, cwd=None, env=None, timeout=3600, check=True, given=None):
    """(code, stdout, stderr); Refused on a failure when check — with what the program said. given: its stdin."""
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                           **({"input": given} if given is not None else {"stdin": subprocess.DEVNULL}))
    except OSError as e:
        raise Refused(f"{os.path.basename(cmd[0])} cannot start here: {e.strerror or e}") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"{os.path.basename(cmd[0])} {' '.join(cmd[1:3])}: no answer in {timeout} s") from None
    if check and r.returncode:
        raise Refused(f"{os.path.basename(cmd[0])} {' '.join(cmd[1:3])}: {(r.stderr or r.stdout).strip()[-1500:]}")
    return r.returncode, r.stdout, r.stderr


def platform_of(arch):
    return f"mac-{arch}"


def base_name(version, flavor, arch, check=False):
    """A check build's files say so in their names: they never pass for a release's (desktop.py --only-hub)."""
    return f"{NAME}-{version}{'-open' if flavor == 'open' else ''}{'-check' if check else ''}-{platform_of(arch)}"


def sheet_name(version, flavor, check=False):
    return f"desktop-{version}{'-open' if flavor == 'open' else ''}{'-check' if check else ''}.json"


def bundle_of(flavor, check=False):
    """The app's identifier: a check build is another app (its own data, its own single-instance lock, its own place in
    LaunchServices) — never the one a person may already have."""
    return IDS[flavor] + (".check" if check else "")


def package_version():
    with open(os.path.join(DESKTOP, "package.json")) as f:
        return json.load(f)["version"]


# --- the signing settings

def settings(path, notarize=True):
    """The Developer ID's settings, checked: Stop naming what is missing. Files are read where they are; secrets are
    never printed."""
    path = os.path.expanduser(path or SIGNING)
    need = ("a .p12 of the Developer ID Application certificate with its password file (or that identity in this "
            "account's keychain) and an App Store Connect API key (.p8, its key id, the issuer)")
    try:
        with open(path) as f:
            s = json.load(f)
    except FileNotFoundError:
        raise Stop(f"Developer ID: no signing settings in {path} — it needs {need}. Without them the app is built ad hoc "
                   "(--sign adhoc)") from None
    except (OSError, ValueError) as e:
        raise Stop(f"Developer ID: {path} cannot be read as JSON ({e})") from None
    if not isinstance(s, dict):
        raise Stop(f"Developer ID: {path} is not a JSON object")
    missing = [k for k in ("identity", "team") if not isinstance(s.get(k), str) or not s[k].strip()]
    if s.get("team") and not re.fullmatch(r"[A-Z0-9]{10}", str(s["team"])):
        missing.append("team (10 letters and digits)")
    if bool(s.get("p12")) != bool(s.get("p12_password_file")):
        missing.append("p12 and p12_password_file together")
    for k in ("p12", "p12_password_file"):
        if s.get(k) and not os.path.isfile(os.path.expanduser(s[k])):
            missing.append(f"{k}: no file {s[k]}")
    if notarize:
        n = s.get("notary") if isinstance(s.get("notary"), dict) else {}
        for k in ("key", "key_id", "issuer"):
            if not isinstance(n.get(k), str) or not n[k].strip():
                missing.append(f"notary.{k}")
        if n.get("key") and not os.path.isfile(os.path.expanduser(n["key"])):
            missing.append(f"notary.key: no file {n['key']}")
    for k in ("p12_password_file",):
        p = s.get(k) and os.path.expanduser(s[k])
        if p and os.path.isfile(p) and os.name == "posix" and os.stat(p).st_mode & 0o077:
            missing.append(f"{k}: readable by others — chmod 600 it")
    n = s.get("notary") if isinstance(s.get("notary"), dict) else {}
    p = n.get("key") and os.path.expanduser(n["key"])
    if notarize and p and os.path.isfile(p) and os.name == "posix" and os.stat(p).st_mode & 0o077:
        missing.append("notary.key: readable by others — chmod 600 it")
    if missing:
        raise Stop(f"Developer ID: {path}: {', '.join(missing)} — it needs {need}")
    return s


KEYCHAIN_LOCK = 3600   # seconds: the build's keychain locks itself after this (every signing unlocks it first)


def stale_keychain(path):
    """A keychain of an earlier build (its temporary work folder), not one of the account's own."""
    return os.path.basename(path) == "signing.keychain-db" and \
        os.path.basename(os.path.dirname(path)).startswith("hub-desktop-build-")


def listed_keychains():
    _, out, _ = run(["security", "list-keychains", "-d", "user"])
    return [x.strip().strip('"') for x in out.splitlines() if x.strip()]


class Keychain:
    """The .p12 in a keychain of this build alone (a random password, in the build's work folder), deleted after it:
    the certificate never stays on the machine. The account's search list gets it in front only while the build signs
    (the certificate's chain is looked up there) and gets back exactly what it held — when the list is empty it is not
    touched at all: `security list-keychains -s` cannot set an empty list again (it writes /Library/Keychains instead),
    and codesign still finds the identity through --keychain. The identity is the SHA-1 of the valid certificate of the
    settings' name: never another one of the same name (an expired one next to its renewal)."""

    def __init__(self, s, work):
        self.s, self.path, self.listed = s, None, None
        if s.get("p12"):
            self.open(s, work)
        try:
            self.identity = self.find(s["identity"])
        except BaseException:
            self.close()
            raise

    def open(self, s, work):
        # the list as it was, read before create-keychain adds ours; a keychain an earlier build left behind (killed
        # before it could clean up) is dropped from it, nothing else
        had = [k for k in listed_keychains() if not stale_keychain(k)]
        self.path = os.path.join(work, "signing.keychain-db")
        self.password = secrets.token_urlsafe(24)
        run(["security", "create-keychain", "-p", self.password, self.path])
        try:
            # locks itself after an hour, not on sleep: a notarization waits for hours and the .dmg is signed after it,
            # so every signing unlocks it first (unlock()); a build killed midway leaves it locked
            run(["security", "set-keychain-settings", "-u", "-t", str(KEYCHAIN_LOCK), self.path])
            self.unlock()
            # the .p12's own password never goes on a command line (ps shows it): openssl reads it on its stdin and
            # wraps the certificate again under a password of this build alone; the key is never readable by others
            with open(os.path.expanduser(s["p12_password_file"])) as f:
                p12_password = f.read().strip()
            fresh = secrets.token_urlsafe(24)
            pem, p12 = os.path.join(work, "identity.pem"), os.path.join(work, "identity.p12")
            mask = os.umask(0o077)
            try:
                run([OPENSSL, "pkcs12", "-in", os.path.expanduser(s["p12"]), "-nodes", "-out", pem,
                     "-passin", "stdin"], given=p12_password + "\n")
                run([OPENSSL, "pkcs12", "-export", "-in", pem, "-out", p12, "-passout", "stdin"], given=fresh + "\n")
                run(["security", "import", p12, "-k", self.path, "-P", fresh, "-T", "/usr/bin/codesign",
                     "-f", "pkcs12"])
            finally:
                os.umask(mask)
                for p in (pem, p12):
                    if os.path.exists(p):
                        os.unlink(p)
            run(["security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k",
                 self.password, self.path])
            if had:
                self.listed = had
                run(["security", "list-keychains", "-d", "user", "-s", self.path, *had])
        except BaseException:
            self.close()
            raise

    def unlock(self):
        if self.path:
            run(["security", "unlock-keychain", "-p", self.password, self.path])

    def find(self, name):
        """The SHA-1 of the one valid code signing identity named so (in the build's keychain, else the account's)."""
        _, out, _ = run(["security", "find-identity", "-v", "-p", "codesigning", *([self.path] if self.path else [])])
        found = sorted({h for h, n in re.findall(r'^\s*\d+\)\s+([0-9A-F]{40})\s+"(.*)"\s*$', out, re.M) if n == name})
        if len(found) != 1:
            _, every, _ = run(["security", "find-identity", "-p", "codesigning",
                               *([self.path] if self.path else [])], check=False)
            why = re.findall(r'"' + re.escape(name) + r'"\s*\(([^)]*)\)', every)
            raise Refused(f"Developer ID: {len(found)} valid identities named {name!r}" +
                          (f" ({', '.join(sorted(set(why)))}: its chain to Apple is not complete here — the Developer "
                           "ID intermediate certificate of Apple's certificate authority is missing)" if why else ""))
        return found[0]

    def args(self):
        return ["--keychain", self.path] if self.path else []

    def close(self):
        if not self.path:
            return
        if self.listed is not None:
            run(["security", "list-keychains", "-d", "user", "-s", *self.listed], check=False)
            self.listed = None
        run(["security", "delete-keychain", self.path], check=False)
        self.path = None


# --- staging and assembling (any OS)

def node():
    path = shutil.which("node")
    if not path:
        raise Refused("no node on PATH: the app is assembled by @electron/packager (Node 22.12+)")
    _, out, _ = run([path, "--version"])
    got = tuple(int(x) for x in re.findall(r"\d+", out)[:2])
    if got < NODE_MIN:
        raise Refused(f"node {out.strip()}: @electron/packager needs {NODE_MIN[0]}.{NODE_MIN[1]}+")
    return path


def texts(lang_dir=os.path.join(REPO, "i18n")):
    """{lang: {app.* key: text}} of the core's catalogs that have any."""
    out = {}
    for name in sorted(os.listdir(lang_dir)):
        lang = name[:-5]
        if not name.endswith(".json") or not LANG.fullmatch(lang):
            continue
        with open(os.path.join(lang_dir, name), encoding="utf-8") as f:
            cat = json.load(f)
        own = {k: v for k, v in cat.items() if k.startswith("app.") and isinstance(v, str)}
        if own:
            out[lang] = own
    if MIC not in out.get("en", {}):
        raise Refused(f"i18n/en.json has no {MIC}: the app would ask for the microphone without a reason")
    return out


def core_files(staged):
    """{name beside the screens: the core's file} of desktop/src/ui.mjs CORE_FILES (read from the source: one list)."""
    with open(os.path.join(staged, "src", "ui.mjs"), encoding="utf-8") as f:
        m = re.search(r"CORE_FILES\s*=\s*Object\.freeze\((\{[^}]*\})\)", f.read())
    if not m:
        raise Refused("desktop/src/ui.mjs names no CORE_FILES")
    files = json.loads(m.group(1))
    for name, rel in files.items():
        if "/" in name or not os.path.isfile(os.path.join(REPO, rel)):
            raise Refused(f"CORE_FILES {name}: {rel} is not a file of the core")
    return files


INSTALL_URL, INSTALL_KEY = b"@@HUB_DELIVER_URL@@", b"@@HUB_DELIVER_KEY@@"
SCRIPT_TEXT = re.compile(rb"[\t\r\n\x20-\x7e]+")


def install_script(flavor, deliver_url=None, deliver_key=None, pages=None):
    """The line's own install.sh of this release (deploy/oneline/install.sh) as the app carries it: the team's with the
    delivery server and the build key written in (upload.py script and the server do the same), the open one with its
    pages and the open flavor (tools/package/pages.py). (bytes, bound): unbound — the marks stay and the script itself
    says it names no server; such an app only goes to a stand."""
    with open(os.path.join(REPO, "deploy", "oneline", "install.sh"), "rb") as f:
        data = f.read().replace(b"\r\n", b"\n")
    bound = False
    if flavor == "open" and pages:
        import pages as pages_mod
        data, bound = pages_mod.open_script("install.sh", data, pages.rstrip("/")), True
    elif flavor == "team" and deliver_url and deliver_key:
        if data.count(INSTALL_URL) != 1 or data.count(INSTALL_KEY) != 1:
            raise Refused("deploy/oneline/install.sh: not one server mark and one key mark")
        data, bound = data.replace(INSTALL_URL, deliver_url.rstrip("/").encode("ascii")) \
            .replace(INSTALL_KEY, deliver_key.encode("ascii")), True
    if not SCRIPT_TEXT.fullmatch(data):
        raise Refused("install.sh: not printable ASCII")
    return data, bound


def source_into(staged, url, key, pages, sign):
    """deliver.json beside the app's code (in app.asar): where the app asks for its own update (desktop/src/update.mjs)
    — the team's server and build key and how the app is signed (Squirrel.Mac replaces only a Developer ID app), or the
    open build's pages. None of them — no file: the app never asks. The open build gets none yet: its pages publish no
    "desktop" (tools/package/pages.py) — it learns of a new release from the GitHub release, as before (spec §7.2)."""
    del pages   # the open build's: see above
    doc = {"url": url, "key": key, "sign": sign} if url and key else None
    if doc is None:
        return None
    os.makedirs(staged, exist_ok=True)
    path = os.path.join(staged, "deliver.json")
    with open(path, "w") as f:
        json.dump(doc, f)
    return path


SEED = "seed"
CLAUDE_PLATFORMS = {"arm64": "darwin-arm64", "x64": "darwin-x64"}


def seed_tag(src):
    """The release a factory's output folder is of (its release.json)."""
    try:
        with open(os.path.join(src, "release.json")) as f:
            tag = json.load(f).get("tag")
    except (OSError, ValueError) as e:
        raise Stop(f"--seed-from {src}: no release.json of tools/package/factory.py ({e})") from None
    if not isinstance(tag, str) or not re.fullmatch(r"v\d+\.\d+\.\d+[0-9A-Za-z.-]*", tag):
        raise Stop(f"--seed-from {src}: release.json names no tag")
    return tag


def seed_env(src, tag, flavor, arch):
    """(archive, its sheet) of the platform's environment in a factory's output folder (tools/package/factory.py),
    checked: its sheet names this platform and tag, and the archive's size and sha256 are the sheet's."""
    plat = platform_of(arch)
    stem = f"agents-hub-{tag}{'-open' if flavor == 'open' else ''}-{plat}"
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


def release_pins(env):
    """(CLAUDE_TESTED, versions.json "chrome") of the release the environment archive carries (its code-seed): the seed
    takes Claude Code and Chrome of that release, never of the checkout the build runs from."""
    import tarfile
    found = {}
    try:
        with tarfile.open(env, "r:gz") as tar:
            for m in tar:
                at = "/" + m.name.lstrip("./")   # with or without a top folder in the archive
                if m.isfile() and at.endswith(("/code-seed/core/version.py", "/code-seed/tools/package/versions.json")):
                    found[m.name.rsplit("/", 1)[1]] = tar.extractfile(m).read().decode("utf-8")
                if len(found) == 2:
                    break
    except (OSError, tarfile.TarError, UnicodeDecodeError) as e:
        raise Refused(f"{env}: its code cannot be read ({e})") from None
    m = re.search(r'^CLAUDE_TESTED\s*=\s*"([0-9][0-9A-Za-z.+-]*)"', found.get("version.py", ""), re.M)
    try:
        chrome = json.loads(found.get("versions.json", "")).get("chrome")
    except (ValueError, AttributeError):
        chrome = None
    if not m or not isinstance(chrome, dict):
        raise Refused(f"{env}: its code names no CLAUDE_TESTED or no Chrome pin")
    return m.group(1), chrome


def seed_claude(arch, cache, ver):
    """Claude Code `ver` (the release's CLAUDE_TESTED, release_pins) for the platform, from Anthropic's signed release
    (core/claudeinstall): the manifest only after its signature checks out by the pinned key, the binary by its
    sha256 and size there. -> (binary, manifest bytes, signature bytes, the key's bytes, entry): the install checks
    the manifest again with the key from the seed (the pinned fingerprint is the core's), no network."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from core import claudeinstall, pgpsig
    from core import fetch as dl
    plat = CLAUDE_PLATFORMS[arch]
    base = f"{claudeinstall.root()}{claudeinstall.RELEASES}/{ver}"

    def need(url):
        try:
            status, body = dl.small(url)
        except dl.Failed as e:
            raise Refused(f"{url}: {e}") from None
        if status != 200:
            raise Refused(f"{url}: HTTP {status}")
        return body
    raw, sig, key = need(f"{base}/manifest.json"), need(f"{base}/manifest.json.sig"), \
        need(claudeinstall.root() + claudeinstall.KEY_PATH)
    try:
        pgpsig.verify(key, sig, raw, claudeinstall.FINGERPRINT)
    except pgpsig.Invalid as e:
        raise Refused(f"Claude Code {ver}: the manifest's signature does not check out ({e})") from None
    try:
        data = json.loads(raw)
        got = (data.get("platforms") or {}).get(plat) if data.get("version") == ver else None
    except (ValueError, AttributeError):
        raise Refused(f"Claude Code {ver}: the signed manifest is not the form it should be") from None
    if not isinstance(got, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(got.get("checksum"))) or \
            type(got.get("size")) is not int:
        raise Refused(f"Claude Code {ver}: the signed manifest has no {plat}")
    name = got.get("binary") or "claude"
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name):
        raise Refused(f"Claude Code {ver}: a binary named {name!r}")
    dest = os.path.join(cache, "claude", ver, plat, name)
    if not (os.path.isfile(dest) and os.path.getsize(dest) == got["size"] and fetch.sha256(dest) == got["checksum"]):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            dl.download(f"{base}/{plat}/{name}", dest, got["checksum"], got["size"], f"Claude Code {ver}",
                        "desktop.py again")
        except dl.Failed as e:
            raise Refused(f"Claude Code {ver} {plat}: {e}") from None
    return dest, raw, sig, key, {"version": ver, "platform": plat, "name": name, "size": got["size"],
                                 "sha256": got["checksum"]}


def seed_chrome(arch, cache, item):
    """Chrome for Testing for the agents (the release's versions.json "chrome", release_pins — the one its first start
    downloads today), checked by its pinned sha256 and size. -> (zip, entry)."""
    files = item.get("files") if isinstance(item.get("files"), dict) else {}
    pin = files.get(platform_of(arch))
    version = str(item.get("version") or "").split()
    if not isinstance(pin, dict) or not isinstance(pin.get("url"), str) or not pin["url"].startswith("https://") or \
            not re.fullmatch(r"[0-9a-f]{64}", str(pin.get("sha256"))) or type(pin.get("size")) is not int or not version:
        raise Refused(f"the release's versions.json pins no Chrome for {platform_of(arch)} in the form it should be")
    part = {"key": "chrome", "url": pin["url"], "sha256": pin["sha256"], "size": pin["size"], "name": fetch.name_of(pin["url"])}
    try:
        path = fetch.fetch(part, os.path.join(cache, "chrome"))
    except (fetch.Mismatch, OSError) as e:
        raise Refused(f"Chrome for {platform_of(arch)}: {e}") from None
    return path, {"version": version[0], "name": part["name"], "size": pin["size"], "sha256": pin["sha256"]}


def place(src, dst):
    """A file of the seed: a hard link to the checked one in the cache where the disk allows, else a copy."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def make_seed(work, src, tag, flavor, arch, cache):
    """The first install's seed of one platform (spec §10.1): a folder with the environment (its layer inside), Claude
    Code with its signed manifest and the key, Chrome for the agents, and seed.json naming each by size and sha256 —
    what `install.sh --seed` takes instead of the network; install.json is the environment's entry for that script
    (one flat object, the form of a releases.json entry: a shell script reads it). -> (folder, seed.json's document)."""
    folder = os.path.join(work, f"seed-{arch}", SEED)
    shutil.rmtree(os.path.dirname(folder), ignore_errors=True)
    os.makedirs(folder)
    env, sheet = seed_env(src, tag, flavor, arch)
    claude_version, chrome_pin = release_pins(env)
    claude, raw, sig, key, centry = seed_claude(arch, cache, claude_version)
    chrome, chentry = seed_chrome(arch, cache, chrome_pin)
    place(env, os.path.join(folder, os.path.basename(env)))
    with open(os.path.join(folder, "environment.json"), "w") as f:
        json.dump(sheet, f, ensure_ascii=False, indent=1)
    os.makedirs(os.path.join(folder, "claude"))
    place(claude, os.path.join(folder, "claude", centry["name"]))
    with open(os.path.join(folder, "claude", "manifest.json"), "wb") as f:
        f.write(raw)
    with open(os.path.join(folder, "claude", "manifest.json.sig"), "wb") as f:
        f.write(sig)
    with open(os.path.join(folder, "claude", "key.asc"), "wb") as f:
        f.write(key)
    place(chrome, os.path.join(folder, chentry["name"]))
    doc = {"v": 1, "release": tag, "platform": platform_of(arch), "flavor": flavor,
           "environment": {**sheet["archive"], "runtime": sheet["runtime"], "sheet": "environment.json"},
           "claude": {**centry, "path": f"claude/{centry['name']}", "manifest": "claude/manifest.json",
                      "signature": "claude/manifest.json.sig", "key": "claude/key.asc"},
           "chrome": chentry}
    with open(os.path.join(folder, "seed.json"), "w") as f:
        json.dump(doc, f, indent=1)
    with open(os.path.join(folder, "install.json"), "w") as f:
        json.dump({"platform": doc["platform"], "flavor": flavor, "name": sheet["archive"]["name"],
                   "size": sheet["archive"]["size"], "sha256": sheet["archive"]["sha256"],
                   "runtime": sheet["runtime"]}, f)
    return folder, doc


def check_seed(res):
    """[problem] of Resources/seed against its seed.json: every part there with its size and sha256."""
    folder = os.path.join(res, SEED)
    try:
        with open(os.path.join(folder, "seed.json")) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return [f"Resources/seed/seed.json: {e}"]
    if not isinstance(doc, dict):
        return ["Resources/seed/seed.json: not an object"]
    bad = []
    part = {k: doc.get(k) if isinstance(doc.get(k), dict) else {} for k in ("environment", "claude", "chrome")}
    name = lambda v: v if isinstance(v, str) and v else None   # noqa: E731 — a file of the seed is named by a string
    for key, rel in (("environment", name(part["environment"].get("name"))), ("claude", name(part["claude"].get("path"))),
                     ("chrome", name(part["chrome"].get("name")))):
        entry = part[key]
        path = os.path.join(folder, rel or "?")
        if not rel or "/.." in "/" + rel or not os.path.isfile(path):
            bad.append(f"Resources/seed: no {key} ({rel})")
        elif os.path.getsize(path) != entry.get("size") or fetch.sha256(path) != entry.get("sha256"):
            bad.append(f"Resources/seed/{rel}: not the size and sha256 seed.json names")
    for rel in (name(part["claude"].get("manifest")), name(part["claude"].get("signature")),
                name(part["claude"].get("key")), "environment.json"):
        if not rel or not os.path.isfile(os.path.join(folder, rel)):
            bad.append(f"Resources/seed: no {rel}")
    try:   # the install script's entry: the same environment seed.json names
        with open(os.path.join(folder, "install.json")) as f:
            flat = json.load(f)
        env = part["environment"]
        if not isinstance(flat, dict) or [flat.get(k) for k in ("platform", "flavor", "name", "size", "sha256", "runtime")] != \
                [doc.get("platform"), doc.get("flavor"), env.get("name"), env.get("size"), env.get("sha256"),
                 env.get("runtime")]:
            bad.append("Resources/seed/install.json: not the environment seed.json names")
    except (OSError, ValueError) as e:
        bad.append(f"Resources/seed/install.json: {e}")
    return bad


def report_into(staged, a):
    """report.json beside the app's code: the Sentry DSN crash reports go to (desktop/src/report.mjs) — the team's build
    only, from --report-dsn (a file; ~/.config/hub-core/sentry-dsn is where the delivery's lives). None: no reports."""
    if not a.report_dsn:
        return None
    if a.flavor == "open":
        raise Stop("--report-dsn is the team's build's: the open one reports nothing")
    try:
        with open(os.path.expanduser(a.report_dsn)) as f:
            dsn = f.read().strip()
    except OSError as e:
        raise Stop(f"--report-dsn {a.report_dsn}: {e.strerror}") from None
    if not re.fullmatch(r"https://[0-9a-f]{16,64}@[A-Za-z0-9.-]+(:\d+)?/\d{1,20}", dsn):
        raise Stop(f"--report-dsn {a.report_dsn}: not a Sentry DSN (https://<key>@<host>/<project>)")
    os.makedirs(staged, exist_ok=True)
    path = os.path.join(staged, "report.json")
    with open(path, "w") as f:
        json.dump({"dsn": dsn, "environment": "team"}, f)
    return path


def deliver_of(a):
    """(url, key) of --deliver-url and --deliver-key (a 0600 file), or (None, None); Stop on a wrong one."""
    if not a.deliver_url and not a.deliver_key:
        return None, None
    if not (a.deliver_url and a.deliver_key):
        raise Stop("--deliver-url and --deliver-key go together")
    if not re.fullmatch(r"https://[A-Za-z0-9.:\-]+/?|http://(127\.0\.0\.1|localhost)(:\d+)?/?", a.deliver_url):
        raise Stop(f"--deliver-url {a.deliver_url}: https:// and a host (http only on this machine: a stand)")
    import deliver_send
    try:
        key = deliver_send.read_key(a.deliver_key)
    except deliver_send.Stop as e:
        raise Stop(str(e)) from None
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
        raise Stop(f"{a.deliver_key}: not a build key")
    return a.deliver_url.rstrip("/"), key


def stage(work, version, npm=True, mode="release", only=None):
    """desktop/ as the build takes it: its package files, src/ and build/, the version written in, the app.* texts."""
    dst = os.path.join(work, "stage")
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    for name in ("package.json", "package-lock.json"):
        shutil.copy2(os.path.join(DESKTOP, name), dst)
    for name in ("src", "build"):
        shutil.copytree(os.path.join(DESKTOP, name), os.path.join(dst, name),
                        ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    with open(os.path.join(dst, "package.json")) as f:
        pkg = json.load(f)
    pkg["version"] = version          # app.getVersion() reads it
    pkg["hubBuild"] = {"mode": mode}  # src/platform/index.mjs buildMode: only an e2e build takes the e2e's platform
    if only:                          # a check build (buildOnly): it sees these hubs only, never a person's own
        pkg["hubBuild"]["only"] = list(only)
    with open(os.path.join(dst, "package.json"), "w") as f:
        json.dump(pkg, f, indent=2)
        f.write("\n")
    os.makedirs(os.path.join(dst, "i18n"))
    for lang, own in texts().items():
        with open(os.path.join(dst, "i18n", f"{lang}.json"), "w", encoding="utf-8") as f:
            json.dump(own, f, ensure_ascii=False, indent=1, sort_keys=True)
    # the core's files the app's screens show (desktop/src/ui.mjs CORE_FILES): a checkout reads them beside desktop/,
    # the app.asar has no core — a copy beside the screens
    for name, rel in core_files(dst).items():
        target = os.path.join(dst, "src", "ui", name)
        if not os.path.exists(target):
            shutil.copy2(os.path.join(REPO, rel), target)
    if npm:
        npm_path = shutil.which("npm")
        if not npm_path:
            raise Refused("no npm on PATH")
        run([npm_path, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=dst, timeout=1800)
    return dst


def electron_of(staged):
    """(version, checksums) of the locked electron package; it must be the one package.json names exactly."""
    with open(os.path.join(staged, "package.json")) as f:
        want = json.load(f)["devDependencies"]["electron"]
    with open(os.path.join(staged, "node_modules", "electron", "package.json")) as f:
        got = json.load(f)["version"]
    if got != want:
        raise Refused(f"electron {got} is installed and package.json names {want}: the build takes one exact version")
    with open(os.path.join(staged, "node_modules", "electron", "checksums.json")) as f:
        return got, json.load(f)


def electron_zip(staged, arch, cache, opener=urllib.request.urlopen, os_name="darwin"):
    """The folder holding electron-v<V>-<os>-<arch>.zip, checked by its sha256 (the locked package's checksums).
    os_name: darwin for the app; linux only for the test that runs the e2e on a packaged app."""
    version, sums = electron_of(staged)
    name = f"electron-v{version}-{os_name}-{arch}.zip"
    digest = sums.get(name)
    if not digest or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Refused(f"the electron package names no sum for {name}")
    folder = os.path.join(cache, "electron", version, arch if os_name == "darwin" else f"{os_name}-{arch}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if os.path.exists(path) and fetch.sha256(path) == digest:
        return folder
    url = f"https://github.com/electron/electron/releases/download/v{version}/{name}"
    tmp = path + ".part"
    try:
        with opener(url, timeout=120) as r, open(tmp, "wb") as f:
            got = 0
            while chunk := r.read(1 << 20):
                got += len(chunk)
                if got > MAX_ZIP:
                    raise Refused(f"{name}: more than {MAX_ZIP >> 20} MB — not Electron's zip")
                f.write(chunk)
        if fetch.sha256(tmp) != digest:
            raise Refused(f"{name}: its sha256 is not the electron package's {digest} — not building")
        os.replace(tmp, path)
    except OSError as e:          # the network (URLError, a timeout) or the disk: a reason, not a traceback
        raise Refused(f"{name}: {url}: {getattr(e, 'reason', None) or e}") from None
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return folder


def node_json(staged, *args, timeout=600):
    """The JSON line build/package.mjs answers with; Refused when it answers none."""
    _, out, err = run([node(), os.path.join(staged, "build", "package.mjs"), *args], cwd=staged, timeout=timeout)
    lines = out.strip().splitlines()
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        raise Refused(f"package.mjs {args[0]}: no answer ({(err or out).strip()[-500:]})") from None


def plan(staged, flavor, mode, sign="developer-id"):
    """What this build must carry (build/package.mjs plan): fuses, entitlements per program, name, scheme, macOS.
    sign: how it is signed — an ad hoc build keeps its cookies without the Keychain (build/fuses.mjs)."""
    return node_json(staged, "plan", f"{flavor}:{mode}:{sign}")


def assemble(staged, out, arch, version, flavor, mode, zip_dir, icon=None, script=None, os_name="darwin", check=False,
             sign="developer-id"):
    """Hub.app (unsigned, fuses flipped) by package.mjs, with install/install.sh (script: its bytes, install_script)
    among its resources; its path. os_name linux: the same app for Linux, only for the e2e of a packaged app. sign: how
    desktop.py will sign it (the fuses differ)."""
    microphone = texts()["en"][MIC]
    extra = os.path.join(os.path.dirname(staged), f"extra-{os_name}-{arch}")
    shutil.rmtree(extra, ignore_errors=True)
    os.makedirs(os.path.join(extra, "install"))
    with open(os.path.join(extra, "install", "install.sh"), "wb") as f:
        f.write(script if script is not None else install_script(flavor)[0])
    job = {"dir": staged, "out": out, "arch": arch, "version": version, "build": version, "platform": os_name,
           "bundleId": bundle_of(flavor, check), "extra": [os.path.join(extra, "install")],
           "flavor": flavor, "mode": mode, "sign": sign, "zipDir": zip_dir, "icon": icon, "microphone": microphone}
    path = os.path.join(os.path.dirname(staged), f"job-{os_name}-{arch}.json")
    with open(path, "w") as f:
        json.dump(job, f)
    app = node_json(staged, "package", path, timeout=1800)["app"]
    if os_name == "darwin":
        localize(app)
    return app


def lproj(lang):
    return lang.replace("-", "_") + ".lproj"      # pt-BR → pt_BR.lproj, as Electron's own folders are named


def strings_text(pairs):
    def q(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return "".join(f"{q(k)} = {q(v)};\n" for k, v in pairs.items())


def localize(app):
    """InfoPlist.strings of each language whose catalog has the microphone's reason (English stands in Info.plist)."""
    res = os.path.join(app, "Contents", "Resources")
    for lang, own in texts().items():
        if lang == "en" or MIC not in own:
            continue
        folder = os.path.join(res, lproj(lang))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "InfoPlist.strings"), "w", encoding="utf-8") as f:
            f.write(strings_text({"NSMicrophoneUsageDescription": own[MIC]}))


# --- signing (a Mac)

def is_bundle(path):
    return path.endswith((".app", ".framework")) and os.path.isdir(path) and not os.path.islink(path)


def bundle_main(path):
    """Is path the main program of the bundle it lies in (signed by signing that bundle)?"""
    parts = path.split(os.sep)
    if len(parts) >= 3 and parts[-2] == "MacOS" and parts[-3] == "Contents" and len(parts) >= 4 \
            and parts[-4].endswith(".app"):
        return True
    # X.framework/Versions/<v>/X
    return len(parts) >= 4 and parts[-3] == "Versions" and parts[-4] == parts[-1] + ".framework"


def role(path):
    """Which SIGNED_WITH entry a program or bundle is: "app", "Helper (Renderer)", … or None."""
    base = os.path.basename(path)
    if base == NAME + ".app":
        return "app"
    if base.startswith(NAME + " Helper") and base.endswith(".app"):
        return base[len(NAME) + 1:-4]
    return None


def sign_order(app):
    """[path] to sign, deepest first: every Mach-O that is not a bundle's main program, each nested bundle after its
    insides, the app last. Links are never signed (codesign follows the bundle's own). Resources/seed is data the app
    carries, not its code: Claude Code there keeps Anthropic's signature (and the seed's files may be links to the
    build's checked cache — a signature written into them would change it)."""
    items = []
    contents = os.path.join(app, "Contents")
    seed = os.path.join(contents, "Resources", SEED)
    for d, dirs, names in os.walk(contents):
        if d == seed or d.startswith(seed + os.sep):
            dirs[:] = []
            continue
        for n in dirs:
            p = os.path.join(d, n)
            if is_bundle(p):
                items.append(p)
        for n in names:
            p = os.path.join(d, n)
            if not os.path.islink(p) and macapp.macho(p) and not bundle_main(os.path.relpath(p, os.path.dirname(app))):
                items.append(p)
    items.sort(key=lambda p: (-p.count(os.sep), p))
    return items + [app]


def entitlements_of(path, signed_with):
    return list(signed_with.get(role(path) or "", []))


def entitlement_file(work, names):
    key = hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest()[:12]
    path = os.path.join(work, f"entitlements-{key}.plist")
    with open(path, "wb") as f:
        plistlib.dump({n: True for n in sorted(names)}, f)
    return path


def sign(app, how, work, signed_with, identity=None, keychain=None):
    """Sign every item of sign_order; [{path, entitlements}] of what was signed."""
    done = []
    if keychain:
        keychain.unlock()
    for p in sign_order(app):
        cmd = ["codesign", "--force"]
        ents = []
        if how == "developer-id":
            ents = entitlements_of(p, signed_with)
            cmd += ["--sign", identity, "--options", "runtime", "--timestamp", *(keychain.args() if keychain else [])]
            if ents:
                cmd += ["--entitlements", entitlement_file(work, ents)]
        else:
            cmd += ["--sign", "-"]
        run(cmd + [p], timeout=600)
        done.append({"path": os.path.relpath(p, os.path.dirname(app)), "entitlements": ents})
    return done


def notarize(path, s, out_dir, label):
    """notarytool submit --wait; the submission's id, or Refused with Apple's log written beside the sheet."""
    n = s["notary"]
    key = ["--key", os.path.expanduser(n["key"]), "--key-id", n["key_id"], "--issuer", n["issuer"]]
    _, out, err = run(["xcrun", "notarytool", "submit", path, *key, "--wait", "--timeout", NOTARY_WAIT,
                       "--output-format", "json"], timeout=3 * 3600, check=False)
    try:
        got = json.loads(out)
    except ValueError:
        got = None
    if not isinstance(got, dict):
        raise Refused(f"notarytool for {label}: no answer it can read: {(out.strip() or err.strip())[-800:]}")
    sid, status = got.get("id"), got.get("status")
    if status != "Accepted":
        if sid:
            _, log, _ = run(["xcrun", "notarytool", "log", sid, *key], timeout=600, check=False)
            with open(os.path.join(out_dir, f"notary-{label}-{sid}.json"), "w") as f:
                f.write(log)
        raise Refused(f"notarization of {label}: {status or 'no status'} (id {sid}) — Apple's log beside the sheet")
    return sid


# --- the checks

def asar_header_hash(path):
    """sha256 of app.asar's header (what ElectronAsarIntegrity names): a pickle of the header's JSON text."""
    return hashlib.sha256(asar_header(path)).hexdigest()


def asar_has(path, rel):
    """Is the file rel ("src/ui/logo.svg") in app.asar?"""
    node = json.loads(asar_header(path))
    for part in rel.split("/"):
        node = (node.get("files") or {}).get(part) if isinstance(node, dict) else None
        if node is None:
            return False
    return "files" not in node


def asar_header(path):
    """The JSON text of app.asar's header (the pickle @electron/asar writes)."""
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) < 8:
            raise Refused(f"{path}: not an asar")
        size = int.from_bytes(head[4:8], "little")
        body = f.read(size)
    if len(body) < 8:
        raise Refused(f"{path}: not an asar")
    length = int.from_bytes(body[4:8], "little")
    text = body[8:8 + length]
    if len(text) != length:
        raise Refused(f"{path}: its header is cut short")
    json.loads(text)
    return text


def info_of(app):
    with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
        return plistlib.load(f)


def check_bundle(app, want, flavor, version, bound=False, check=False):
    """The checks no Mac is needed for: Info.plist, app.asar and its integrity, what the bundle must not hold.
    [problem]."""
    bad = []
    info = info_of(app)
    expect = {"CFBundleIdentifier": bundle_of(flavor, check), "CFBundleExecutable": NAME, "CFBundleName": NAME,
              "CFBundleShortVersionString": version, "LSMinimumSystemVersion": want["min_macos"]}
    for k, v in expect.items():
        if info.get(k) != v:
            bad.append(f"Info.plist {k} is {info.get(k)!r}, not {v!r}")
    schemes = [s for t in info.get("CFBundleURLTypes", []) for s in t.get("CFBundleURLSchemes", [])]
    if schemes != [want["scheme"]]:
        bad.append(f"Info.plist names the schemes {schemes}, not [{want['scheme']!r}]")
    if not str(info.get("NSMicrophoneUsageDescription") or "").strip():
        bad.append("Info.plist has no reason for the microphone")
    res = os.path.join(app, "Contents", "Resources")
    asar = os.path.join(res, "app.asar")
    if not os.path.isfile(asar):
        bad.append("no Contents/Resources/app.asar")
    else:
        named = (info.get("ElectronAsarIntegrity") or {}).get("Resources/app.asar") or {}
        if named.get("algorithm") != "SHA256" or named.get("hash") != asar_header_hash(asar):
            bad.append("app.asar does not match ElectronAsarIntegrity of Info.plist")
    for extra in ("app", "default_app.asar", "app.asar.unpacked"):
        if os.path.exists(os.path.join(res, extra)):
            bad.append(f"Contents/Resources/{extra}: the code is only the checked app.asar")
    return bad + check_carried(res, bound)


def check_carried(res, bound):
    """What the app's screens need beside its code (res: the resources folder): the line's install.sh of this release
    (bound: the server or pages written in — a release; False: a stand's, its marks left), and the core's files the
    screens show, inside app.asar. [problem]."""
    bad = []
    script = os.path.join(res, "install", "install.sh")
    try:
        with open(script, "rb") as f:
            data = f.read()
    except OSError:
        return ["no Resources/install/install.sh: the setup screen would have no installer"]
    if not SCRIPT_TEXT.fullmatch(data) or not data.startswith(b"#!"):
        bad.append("Resources/install/install.sh is not the line's script")
    elif bound and (INSTALL_URL in data or INSTALL_KEY in data):
        bad.append("Resources/install/install.sh names no server: a release's script has one written in")
    asar = os.path.join(res, "app.asar")
    if os.path.isfile(asar):
        for name in core_files(DESKTOP):
            if not asar_has(asar, f"src/ui/{name}"):
                bad.append(f"app.asar has no src/ui/{name}: the screens would show none")
    return bad


def fuses_of(staged, app):
    return node_json(staged, "fuses", app)


def check_fuses(got, want):
    return [f"fuse {k} is {got.get(k)!r}, not {v!r}" for k, v in want.items() if got.get(k) != v]


def codesign_info(path):
    """{signature: "adhoc"|"developer-id"|other, team, runtime, timestamp, entitlements: [names]} of one item."""
    _, _, err = run(["codesign", "-dv", "--verbose=4", path])
    authority = re.findall(r"^Authority=(.*)$", err, re.M)
    team = (re.search(r"^TeamIdentifier=(.*)$", err, re.M) or [None, None])[1]
    kind = "adhoc" if re.search(r"^Signature=adhoc$", err, re.M) else \
        "developer-id" if authority and authority[0].startswith("Developer ID Application:") else \
        (authority[0] if authority else "unknown")
    flags = (re.search(r"flags=0x[0-9a-f]+\(([^)]*)\)", err) or [None, ""])[1]
    _, xml, _ = run(["codesign", "-d", "--entitlements", "-", "--xml", path], check=False)
    try:
        ents = sorted(plistlib.loads(xml.encode())) if xml.strip() else []
    except Exception:
        ents = ["<unreadable>"]
    return {"signature": kind, "team": None if team in (None, "not set") else team, "runtime": "runtime" in flags,
            "timestamp": bool(re.search(r"^Timestamp=", err, re.M)), "entitlements": ents}


def check_signature(app, how, signed_with, reasons, team=None):
    """[problem] of the signature of every item (a Mac)."""
    bad = []
    code, _, err = run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app], check=False)
    if code:
        bad.append(f"codesign --verify --deep --strict: {err.strip()[-600:]}")
    for p in sign_order(app):
        rel = os.path.relpath(p, os.path.dirname(app))
        got = codesign_info(p)
        if how == "adhoc":
            if got["signature"] != "adhoc":
                bad.append(f"{rel}: signed {got['signature']}, not ad hoc")
            continue
        if got["signature"] != "developer-id" or got["team"] != team:
            bad.append(f"{rel}: signed {got['signature']} of team {got['team']}, not the Developer ID of {team}")
        if not got["runtime"] or not got["timestamp"]:
            bad.append(f"{rel}: without the hardened runtime or a secure timestamp")
        want = sorted(entitlements_of(p, signed_with))
        if got["entitlements"] != want:
            bad.append(f"{rel}: entitlements {got['entitlements']}, not {want}")
        stray = [e for e in got["entitlements"] if e not in reasons]
        if stray:
            bad.append(f"{rel}: entitlements off the list: {stray}")
    return bad


def check_gatekeeper(app):
    bad = []
    # spctl is in /usr/sbin, off the PATH of an account without a shell profile (the Mac bridge's)
    spctl = shutil.which("spctl") or "/usr/sbin/spctl"
    code, out, err = run([spctl, "-a", "-t", "exec", "-vv", app], check=False)
    if code or "source=Notarized Developer ID" not in out + err:
        bad.append(f"Gatekeeper: {(out + err).strip()[-300:]}")
    code, out, err = run(["xcrun", "stapler", "validate", app], check=False)
    if code:
        bad.append(f"stapler validate: {(out + err).strip()[-300:]}")
    return bad


def check_budget(sizes, arch, budget_path=BUDGET):
    """[problem] of sizes over desktop/build/budget.json (its "mac-<arch>": {app, dmg, zip} in bytes)."""
    try:
        with open(budget_path) as f:
            budget = json.load(f).get(platform_of(arch)) or {}
    except (OSError, ValueError):
        return [f"no size budget in {budget_path}"]
    return [f"{k}: {sizes[k] / 1e6:.1f} MB over the budget of {v / 1e6:.1f} MB" for k, v in budget.items()
            if isinstance(v, int) and k in sizes and sizes[k] > v]


# --- the update's zip and the .dmg (a Mac)

def background(flavor):
    folder = os.path.join(HERE, "mac")
    return os.path.join(folder, f"desktop-{flavor}.png")


def make_zip(app, target):
    if os.path.exists(target):
        os.unlink(target)
    run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, target])
    return target


def make_dmg(app, target, cache, flavor):
    wheels = [fetch.fetch(w, os.path.join(cache, "dmgbuild")) for w in macapp.DMGBUILD]
    sys.path[:0] = [w for w in wheels if w not in sys.path]
    import dmgbuild
    icns = os.path.join(app, "Contents", "Resources", "electron.icns")
    w, h = WINDOW
    settings_ = {"files": [app], "symlinks": {"Applications": "/Applications"},
                 "icon": icns if os.path.exists(icns) else None, "background": background(flavor),
                 "window_rect": ((200, 120), (w, h)), "icon_size": 112, "text_size": 13, "icon_locations": ICONS,
                 "format": "UDZO", "show_status_bar": False, "show_toolbar": False, "show_pathbar": False,
                 "show_sidebar": False}
    if os.path.exists(target):
        os.unlink(target)
    dmgbuild.build_dmg(target, NAME, settings=settings_)
    return target


def dmg_copy_check(target):
    """A copy of the app taken out of the .dmg keeps its signature. [problem]."""
    mount = tempfile.mkdtemp(prefix="hub-desktop-dmg-")
    copy = tempfile.mkdtemp(prefix="hub-desktop-copy-")
    try:
        run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-mountpoint", mount, target])
        try:
            run(["ditto", os.path.join(mount, NAME + ".app"), os.path.join(copy, NAME + ".app")])
            code, _, err = run(["codesign", "--verify", "--deep", "--strict", os.path.join(copy, NAME + ".app")],
                               check=False)
            return [f"the app out of the .dmg: {err.strip()[-300:]}"] if code else []
        finally:
            run(["hdiutil", "detach", mount], check=False)
    finally:
        shutil.rmtree(mount, ignore_errors=True)
        shutil.rmtree(copy, ignore_errors=True)


# --- the build

def file_entry(path):
    return {"name": os.path.basename(path), "size": os.path.getsize(path), "sha256": fetch.sha256(path)}


def chromium_of(staged, version):
    """Chromium and Node of this Electron, from its release list (the sheet only; none — unknown)."""
    try:
        with urllib.request.urlopen("https://releases.electronjs.org/releases.json", timeout=30) as r:
            for rel in json.load(r):
                if rel.get("version") == version:
                    return {"chromium": rel.get("chrome"), "node": rel.get("node")}
    except (OSError, ValueError):
        pass
    return {"chromium": None, "node": None}


def build_one(a, arch, staged, want, s, keychain, work):
    """One processor's app, zip and .dmg into a.out; its part of the sheet."""
    zip_dir = electron_zip(staged, arch, a.cache)
    out = os.path.join(work, f"app-{arch}")
    shutil.rmtree(out, ignore_errors=True)
    icon = None
    if sys.platform == "darwin":
        icon = os.path.join(work, "Hub.icns")
        if not os.path.exists(icon):
            macapp._deploy_app().make_icon(os.path.join(REPO, "modules", "web", "favicon.svg"), icon)
    check = bool(a.only_hub)
    app = assemble(staged, out, arch, a.version, a.flavor, a.mode, zip_dir, icon, a.script, check=check, sign=a.sign)
    bad = check_bundle(app, want, a.flavor, a.version, a.bound, check=check)
    got = fuses_of(staged, app)
    bad += check_fuses(got, want["fuses"])
    part = {"platform": platform_of(arch), "fuses": got}
    if bad:
        raise Refused(f"{platform_of(arch)}: " + "; ".join(bad))
    # the first install's seed (spec §10.1): a second copy of the same app with Resources/seed — the .dmg's; the
    # update's zip stays the lean one (Squirrel replaces the whole bundle: no seed in every update)
    seeded = None
    if a.seed_from:
        folder, doc = make_seed(work, a.seed_from, a.seed_tag, a.flavor, arch, a.cache)
        seeded = os.path.join(work, f"app-{arch}-seed", NAME + ".app")
        shutil.rmtree(os.path.dirname(seeded), ignore_errors=True)
        os.makedirs(os.path.dirname(seeded))
        shutil.copytree(app, seeded, symlinks=True)
        shutil.copytree(folder, os.path.join(seeded, "Contents", "Resources", SEED), copy_function=place)
        bad = check_seed(os.path.join(seeded, "Contents", "Resources"))
        if bad:
            raise Refused(f"{platform_of(arch)}: " + "; ".join(bad))
        part["seed"] = doc
    if a.assemble_only:
        size, files = tree(seeded or app)
        part.update({"app": {"disk": size, "files": files, "path": seeded or app}, "signed": None})
        return part
    name = base_name(a.version, a.flavor, arch, check)
    copies = [("lean", app)] + ([("seeded", seeded)] if seeded else [])
    for label, path in copies:   # each copy signed, notarized, stapled and checked by itself (its own sums and ids)
        part.setdefault("signed", {})[label] = sign(path, a.sign, work, want["entitlements"],
                                                    keychain and keychain.identity, keychain)
        if a.sign == "developer-id" and not a.no_notarize:
            part.setdefault("notarized", {})[f"app-{label}"] = notarize(
                make_zip(path, os.path.join(work, f"notary-{arch}-{label}.zip")), s, a.out, f"{name}-{label}.app")
            run(["xcrun", "stapler", "staple", path])
        bad = check_signature(path, a.sign, want["entitlements"], want["reasons"], s and s["team"])
        if a.sign == "developer-id" and not a.no_notarize:
            bad += check_gatekeeper(path)
        if bad:
            raise Refused(f"{platform_of(arch)} ({label}): " + "; ".join(bad))
    if part.get("notarized"):
        part["notarized"]["app"] = part["notarized"]["app-lean"]   # the update's (upload.py reads "app")
    part["signed"] = part["signed"]["lean"] if not seeded else part["signed"]
    size, files = tree(seeded or app)
    # each against its own limit: the seeded app and .dmg, the lean app and zip (and a lean .dmg when there is no seed)
    sizes = {"app": size, "app_lean": tree(app)[0]} if seeded else {"app_lean": size}
    z = make_zip(app, os.path.join(a.out, name + ".zip"))
    part["zip"] = file_entry(z)
    sizes["zip"] = part["zip"]["size"]
    if not a.no_dmg:
        d = make_dmg(seeded or app, os.path.join(a.out, name + ".dmg"), a.cache, a.flavor)
        if a.sign == "developer-id":
            keychain.unlock()
            run(["codesign", "--force", "--sign", keychain.identity, "--timestamp", *keychain.args(), d])
            if not a.no_notarize:
                part.setdefault("notarized", {})["dmg"] = notarize(d, s, a.out, name + ".dmg")
                run(["xcrun", "stapler", "staple", d])
                run(["xcrun", "stapler", "validate", d])
        bad = dmg_copy_check(d)
        if bad:
            raise Refused("; ".join(bad))
        part["dmg"] = file_entry(d)
        sizes["dmg" if seeded else "dmg_lean"] = part["dmg"]["size"]
    part["app"] = {"disk": size, "files": files}
    part["sizes"] = sizes
    part["budget"] = check_budget(sizes, arch)
    if part["budget"] and a.mode == "release":
        raise Refused(f"{platform_of(arch)}: " + "; ".join(part["budget"]))
    return part


def build(a):
    if not VERSION.fullmatch(a.version):
        raise Stop(f"version {a.version!r}: X.Y.Z, numbers only (Squirrel.Mac and macOS compare it)")
    if a.flavor == "open" and a.sign == "developer-id":
        raise Stop("the open build is signed ad hoc only")
    if sys.platform != "darwin" and not a.assemble_only:
        raise Refused("the app is signed and packed only on a Mac (codesign, ditto, hdiutil): elsewhere --assemble-only")
    s = settings(a.signing, notarize=not a.no_notarize) if a.sign == "developer-id" and not a.assemble_only else None
    url, key = deliver_of(a)
    if a.flavor == "team" and a.pages or a.flavor == "open" and url:
        raise Stop("--pages is the open build's, --deliver-url the team's")
    a.script, a.bound = install_script(a.flavor, url, key, a.pages)
    if s and not a.bound:
        raise Stop("a Developer ID build goes to people: its install.sh needs the delivery server and the build key "
                   "(--deliver-url, --deliver-key)")
    a.seed_tag = seed_tag(a.seed_from) if a.seed_from else None
    a.only_hub = [n.strip() for n in (a.only_hub or "").split(",") if n.strip()] or None
    if a.only_hub and (s or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", n) for n in a.only_hub)):
        raise Stop("--only-hub: hub names (main, or an instance's), and a check build is never the Developer ID's")
    if s and not a.seed_from:
        raise Stop("a Developer ID build goes to people as a self-contained .dmg: it needs its seed (--seed-from <the "
                   "factory's output of the release>)")
    os.makedirs(a.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hub-desktop-build-")
    keychain = None
    try:
        staged = stage(work, a.version, mode=a.mode, only=a.only_hub)
        source_into(staged, url, key, a.pages, a.sign)
        report_into(staged, a)
        want = plan(staged, a.flavor, a.mode, a.sign)
        version, _ = electron_of(staged)
        if s:
            keychain = Keychain(s, work)
        sheet = {"app": NAME, "version": a.version, "flavor": a.flavor, "mode": a.mode, "sign": a.sign,
                 "bundle_id": bundle_of(a.flavor, bool(a.only_hub)), "electron": version, **chromium_of(staged, version),
                 "commit": commit(), "built_at": datetime.datetime.now(datetime.timezone.utc).strftime(
                     "%Y-%m-%dT%H:%M:%SZ"), "team": s and s["team"],
                 "entitlements": want["entitlements"] if a.sign == "developer-id" else {},
                 **({"only": a.only_hub} if a.only_hub else {}),
                 "install": {"bound": a.bound, **({"server": url} if url else {}),
                             **({"pages": a.pages.rstrip("/")} if a.pages else {})},
                 "builds": {}}
        for arch in a.arch:
            sheet["builds"][platform_of(arch)] = build_one(a, arch, staged, want, s, keychain, work)
        if not a.assemble_only:
            with open(os.path.join(a.out, sheet_name(a.version, a.flavor, bool(a.only_hub))), "w") as f:
                json.dump(sheet, f, ensure_ascii=False, indent=1)
        return sheet
    finally:
        if keychain:
            keychain.close()
        if not a.keep_work:
            shutil.rmtree(work, ignore_errors=True)


def commit():
    try:
        r = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() or None
    except OSError:
        return None


def check(a):
    """`check <Hub.app>`: every check of step 7 on a built app."""
    app = os.path.abspath(a.app)
    s = settings(a.signing, notarize=False) if a.sign == "developer-id" else None
    work = tempfile.mkdtemp(prefix="hub-desktop-check-")
    try:
        staged = stage(work, a.version)
        want = plan(staged, a.flavor, a.mode, a.sign)
        bad = check_bundle(app, want, a.flavor, a.version, a.sign == "developer-id") + \
            check_fuses(fuses_of(staged, app), want["fuses"])
        if sys.platform == "darwin":
            bad += check_signature(app, a.sign, want["entitlements"], want["reasons"], s and s["team"])
            if a.sign == "developer-id":
                bad += check_gatekeeper(app)
        return bad
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="desktop.py", description=__doc__.split("\n\n")[0])
    if argv[:1] == ["check"]:
        ap.add_argument("cmd")
        ap.add_argument("app")
    else:
        ap.add_argument("--out", required=True)
        ap.add_argument("--arch", default=",".join(ARCHES))
        ap.add_argument("--cache", default=os.path.join(os.path.expanduser("~"), ".cache", "hub-package"))
        ap.add_argument("--no-dmg", action="store_true")
        ap.add_argument("--no-notarize", action="store_true")
        ap.add_argument("--assemble-only", action="store_true")
        ap.add_argument("--keep-work", action="store_true")
        ap.add_argument("--deliver-url", help="the team's delivery server, written into the app's install.sh")
        ap.add_argument("--deliver-key", help="a 0600 file with the build key, written in beside it")
        ap.add_argument("--pages", help="the open build's pages, written into its install.sh")
        ap.add_argument("--report-dsn", help="a file with the Sentry DSN of the team's build's crash reports")
        ap.add_argument("--only-hub", help="a check build for a machine with other hubs (a person's own): the hubs "
                                           "it may see, by name (main, or an instance's: hubapp), comma-separated; "
                                           "any other hub there is neither read nor asked")
        ap.add_argument("--seed-from", help="tools/package/factory.py's output of the release: its environments go "
                                            "into the .dmg's app as the first install's seed")
    ap.add_argument("--flavor", choices=("team", "open"), default="team")
    ap.add_argument("--mode", choices=("release", "e2e"), default="release")
    ap.add_argument("--sign", choices=("adhoc", "developer-id"), default="adhoc")
    ap.add_argument("--signing", default=SIGNING)
    ap.add_argument("--version")
    a = ap.parse_args(argv)
    a.version = a.version or package_version()
    try:
        if argv[:1] == ["check"]:
            bad = check(a)
            print("\n".join(bad) if bad else f"{a.app}: every check passed")
            return 1 if bad else 0
        a.arch = [x.strip() for x in a.arch.split(",") if x.strip()]
        if not a.arch or set(a.arch) - set(ARCHES):
            raise Stop(f"--arch: of {', '.join(ARCHES)}")
        a.out = os.path.abspath(a.out)
        sheet = build(a)
    except Stop as e:
        print(f"desktop.py: {e}", file=sys.stderr)
        return 2
    except Refused as e:
        print(f"desktop.py: REFUSED: {e}", file=sys.stderr)
        return 1
    for plat, part in sheet["builds"].items():
        line = f"{plat}: app {part['app']['disk'] / 1e6:.1f} MB, {part['app']['files']} files"
        for k in ("zip", "dmg"):
            if part.get(k):
                line += f"; {part[k]['name']} {part[k]['size'] / 1e6:.1f} MB"
        print(line + (f"; signed {sheet['sign']}" if part.get("signed") else "; unsigned (assembled only)"))
    if not a.assemble_only:
        print(f"sheet: {os.path.join(a.out, sheet_name(a.version, a.flavor, bool(a.only_hub)))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
