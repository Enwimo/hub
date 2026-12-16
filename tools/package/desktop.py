"""The desktop app's build (desktop/README.md): Hub.app for macOS from desktop/, signed from the inside out, the .dmg
people open, the zip its update reads and that zip's feed, each checked, and a sheet of what was made. One build, the
open hub's (the owner, 06.12): it carries no key and no address of a delivery server. It builds only: publishing is
`upload.py <account>/<repo> desktop-v<version> <files> --prerelease`, on the owner's word.

  python3 tools/package/desktop.py --out DIR [--arch arm64,x64] [--mode release|e2e] [--sign adhoc|developer-id]
        [--signing FILE] [--version V] [--cache DIR] [--pages URL] [--seed-from DIR] [--repo ACCOUNT/NAME]
        [--no-dmg] [--no-notarize] [--assemble-only] [--only-hub NAMES [--update-api URL]]
  python3 tools/package/desktop.py kit --out DIR --team TEAM --pages URL --seed-from DIR [--arch …] [--version V]
        [--launcher]
  python3 tools/package/desktop.py finish <kit> --team TEAM --out DIR [--cache DIR]
  python3 tools/package/desktop.py check <Hub.app> [--mode …] [--sign …] [--signing FILE] [--version V]

The release people get is signed with the Developer ID of the Mac that holds the certificate (the owner's own, by his
word on its card): `kit` makes the apps there is to sign — built for the Developer ID (its fuses, its update), unsigned
— and puts desktop_sign.py beside them as sign.py (--launcher: the team's launcher of the hub's service too, built anew
by deploy/mac/app.py); that Mac runs `python3 sign.py <kit> --team TEAM --notary-profile <profile>` and gives back
<kit>/signed/; `finish` checks every signed app against the receipt of the kit that stayed here
(<kit>.receipt.json: kit.json must be those bytes) — every file the same but what a signature adds, the fuses and the
entitlements of this source, the Developer ID of --team on every program, the hardened runtime, Gatekeeper's
"Notarized Developer ID", the stapled ticket — and makes of them the .dmg, the zip and its feed. A build people get
(a kit, --sign developer-id) is --mode release, made of a working copy with nothing changed against the commit it
names (kit --commit: the core's commit when the working copy is an archive of it made one commit of its own, as the
Mac bridge's; the sheet keeps that commit's tree too). A Mac with the certificate and an
App Store Connect key at hand builds and signs in one go (--sign developer-id, the signing settings below).

For each processor of --arch (both by default: no universal app, it would be twice the size), on the first failure
the build stops and says why:
1. a staged copy of desktop/ (package.json, its lock, src/, build/) with the app.* texts of the core's catalogs
   (i18n/<lang>.json — what the app shows), then `npm ci --ignore-scripts`: every package as the lock pins it, no
   install script runs;
2. Electron's zip for macOS, its sha256 from the checksums of the locked `electron` package: nothing unchecked goes in;
3. Hub.app by desktop/build/package.mjs (@electron/packager, no signing): app.asar with its integrity in Info.plist,
   the icons8-hub: scheme, the microphone's reason (InfoPlist.strings of each language that has it), macOS 13.5+,
   Electron's LICENSE and LICENSES.chromium.html inside Contents/Resources; then the fuses of desktop/build/fuses.mjs;
4. the signature from the inside out — every program and library, each framework and helper, the app last: ad hoc
   (`-`), or the Developer ID of the signing settings with the hardened runtime, a secure timestamp and the
   entitlements of build/fuses.mjs (SIGNED_WITH; an entitlement off that list stops the release);
5. with the Developer ID: notarization (notarytool with the App Store Connect key of the settings, waiting for its
   answer — a refusal stops the release, Apple's log beside the sheet) and the ticket stapled to the app;
6. the update's zip (ditto, the form Squirrel.Mac takes) and the .dmg (dmgbuild, the wheels desktop_dmg.py pins): the app,
   a link to Applications, the picture; with the signing settings here the .dmg is signed, notarized and stapled too
   (`finish` leaves it unsigned: the notarized app inside carries its stapled ticket); with the Developer ID the
   zip's feed too — Hub-<version>-mac-<arch>.feed.json, Squirrel.Mac's static JSON naming the zip on the GitHub
   release of the tag desktop-v<version> (--repo, icons8/hub by default);
7. the checks (also `check <Hub.app>`): codesign --verify --deep --strict, the fuses read back, the entitlements of
   every program, Info.plist, app.asar against its integrity, the signature's kind and Team ID, Gatekeeper and the
   ticket of a notarized app, a copy taken out of the .dmg keeps its signature, the sizes within
   desktop/build/budget.json, Electron's licenses inside, and the seed (Resources/seed) holding the environment only —
   never Claude Code, Chrome, ffmpeg or git, neither beside it nor inside its archive (the hub downloads each).
In <out>: Hub-<version>-mac-<arch>.zip, .dmg and (Developer ID) .feed.json, and desktop-<version>.json — the sheet:
Electron, Chromium and Node, sizes and sha256, the fuses, the entitlements, the signature, the notarization's ids.

The app carries the line's own install.sh of this release (Contents/Resources/install/; the setup screen runs it), the
open build's, its pages written in (--pages); without them the script stays unbound — it says it names no server —
and such an app goes only to a stand: a Developer ID build and a kit are refused without them. Beside its code
(update.json in app.asar) the app gets where its releases are (--repo) and how it is signed: Squirrel.Mac replaces only
a Developer ID app; a check build (--only-hub) may name a stand-in list of releases on this machine (--update-api).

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
import desktop_sign  # noqa: E402 — the signature: the same file the Mac with the certificate runs as sign.py
import fetch  # noqa: E402
import desktop_dmg  # noqa: E402 — the zip, the .dmg (the pinned dmgbuild) and the icon (deploy/mac/app.py)
from build import Refused, tree  # noqa: E402
from desktop_dmg import ICONS, WINDOW, background, dmg_copy_check, make_dmg, make_zip  # noqa: E402,F401
# the first install's seed (desktop_seed.py): the release's environment, checked, nothing the app never carries
from desktop_seed import (CONTRACT, FLAVOR, NOT_OURS, archive_names, check_seed, contract, make_seed,  # noqa: E402,F401
                          not_ours, place, platform_of, seed_env)
from desktop_sign import (SEED, bundle_main, check_gatekeeper, check_signature, codesign_info,  # noqa: E402,F401
                          entitlement_file, entitlements_of, is_bundle, role, sign, sign_order)

NAME = "Hub"
BUNDLE_ID = desktop_sign.BUNDLE_ID   # one build (06.12): the id the Mac checks of D8 were made with; the signer's own
REPO_DEFAULT = "icons8/hub"            # where the app's releases are: pre-releases desktop-v<version>
ARCHES = ("arm64", "x64")
SIGNING = os.path.join("~", ".config", "hub-core", "sign-mac.json")
BUDGET = os.path.join(DESKTOP, "build", "budget.json")
# numbers only: macOS and Squirrel.Mac compare CFBundleVersion, which takes no pre-release mark (1.0.0-beta.1 and
# 1.0.0-beta.2 would be one version to them)
VERSION = re.compile(r"\d+\.\d+\.\d+")
REPO_NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
LANG = re.compile(r"[a-z]{2}(-[A-Z]{2})?")
MAX_ZIP = 400 << 20          # Electron's zip for one processor is ≈ 120 MB
NODE_MIN = (22, 12)          # @electron/packager's own minimum
MIC = "app.plist.microphone"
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


def base_name(version, arch, check=False):
    """A check build's files say so in their names: they never pass for a release's (desktop.py --only-hub)."""
    return f"{NAME}-{version}{'-check' if check else ''}-{platform_of(arch)}"


def sheet_name(version, check=False):
    return f"desktop-{version}{'-check' if check else ''}.json"


def bundle_of(check=False):
    """The app's identifier: a check build is another app (its own data, its own single-instance lock, its own place in
    LaunchServices) — never the one a person may already have."""
    return BUNDLE_ID + (".check" if check else "")


def tag_of(version):
    """The GitHub release of a version of the app: desktop-v<version> — never v<…>, the tags hubs of git take."""
    return f"desktop-v{version}"


def feed_of(version, arch, repo, notes=""):
    """Squirrel.Mac's static JSON feed of one release for one processor: it names the zip on that release's page."""
    zip_url = f"https://github.com/{repo}/releases/download/{tag_of(version)}/{base_name(version, arch)}.zip"
    return {"currentRelease": version, "releases": [{"version": version, "updateTo": {
        "version": version, "name": f"{NAME} {version}", "notes": notes,
        "pub_date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "url": zip_url}}]}


def package_version():
    with open(os.path.join(DESKTOP, "package.json")) as f:
        return json.load(f)["version"]


# --- the signing settings

def settings(path, notarize=True):
    """The Developer ID's settings, checked: Stop naming what is missing. Files are read where they are; secrets are
    never printed."""
    path = os.path.expanduser(path or SIGNING)
    s = settings_file(path)
    missing = identity_missing(s) + (notary_missing(s) if notarize else [])
    if missing:
        raise Stop(f"Developer ID: {path}: {', '.join(missing)} — it needs {SIGNING_NEEDS}")
    return s


SIGNING_NEEDS = ("a .p12 of the Developer ID Application certificate with its password file (or that identity in this "
                 "account's keychain) and an App Store Connect API key (.p8, its key id, the issuer)")


def settings_file(path):
    """The signing settings' JSON object; Stop when there is none or it is not one."""
    try:
        with open(path) as f:
            s = json.load(f)
    except FileNotFoundError:
        raise Stop(f"Developer ID: no signing settings in {path} — it needs {SIGNING_NEEDS}. Without them the app is "
                   "built ad hoc (--sign adhoc)") from None
    except (OSError, ValueError) as e:
        raise Stop(f"Developer ID: {path} cannot be read as JSON ({e})") from None
    if not isinstance(s, dict):
        raise Stop(f"Developer ID: {path} is not a JSON object")
    return s


def open_to_others(p):
    """A secret's file others of this machine may read (POSIX): chmod 600 it."""
    return bool(p) and os.path.isfile(p) and os.name == "posix" and bool(os.stat(p).st_mode & 0o077)


def identity_missing(s):
    """[what is missing] of the identity: its name and Team ID, a .p12 with its password file (both or neither)."""
    missing = [k for k in ("identity", "team") if not isinstance(s.get(k), str) or not s[k].strip()]
    if s.get("team") and not re.fullmatch(r"[A-Z0-9]{10}", str(s["team"])):
        missing.append("team (10 letters and digits)")
    if bool(s.get("p12")) != bool(s.get("p12_password_file")):
        missing.append("p12 and p12_password_file together")
    missing += [f"{k}: no file {s[k]}" for k in ("p12", "p12_password_file")
                if s.get(k) and not os.path.isfile(os.path.expanduser(s[k]))]
    if open_to_others(s.get("p12_password_file") and os.path.expanduser(s["p12_password_file"])):
        missing.append("p12_password_file: readable by others — chmod 600 it")
    return missing


def notary_missing(s):
    """[what is missing] of the App Store Connect key notarytool signs in with."""
    n = s.get("notary") if isinstance(s.get("notary"), dict) else {}
    missing = [f"notary.{k}" for k in ("key", "key_id", "issuer") if not isinstance(n.get(k), str) or not n[k].strip()]
    p = n.get("key") and os.path.expanduser(n["key"])
    if p and not os.path.isfile(p):
        missing.append(f"notary.key: no file {n['key']}")
    if open_to_others(p):
        missing.append("notary.key: readable by others — chmod 600 it")
    return missing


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
        try:
            return desktop_sign.find_identity(name, keychain=self.path)
        except desktop_sign.Refused as e:
            raise Refused(str(e)) from None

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


# the script's server mark: the open build's pages are written in there; its key mark stays — the open build has none
INSTALL_URL = b"@@HUB_DELIVER_URL@@"
SCRIPT_TEXT = re.compile(rb"[\t\r\n\x20-\x7e]+")


def install_script(pages=None):
    """The line's own install.sh of this release (deploy/oneline/install.sh) as the app carries it: the open build's,
    its pages and the open flavor written in (tools/package/pages.py) — the hub the app installs updates from them.
    (bytes, bound): unbound — the marks stay and the script itself says it names no server; such an app only goes to a
    stand. Never a delivery server or a build key: that server is the line's alone (06.12)."""
    with open(os.path.join(REPO, "deploy", "oneline", "install.sh"), "rb") as f:
        data = f.read().replace(b"\r\n", b"\n")
    bound = False
    if pages:
        import pages as pages_mod
        data, bound = pages_mod.open_script("install.sh", data, pages.rstrip("/")), True
    if not SCRIPT_TEXT.fullmatch(data):
        raise Refused("install.sh: not printable ASCII")
    return data, bound


def update_into(staged, repo, sign, api=None):
    """update.json beside the app's code (in app.asar): where the app reads its own releases (desktop/src/update.mjs) —
    the GitHub repository and how the app is signed (Squirrel.Mac replaces only a Developer ID app); api: a stand-in
    list of a check build (this machine only, the app takes it only with check)."""
    doc = {"repo": repo, "sign": sign, **({"check": True, "api": api} if api else {})}
    os.makedirs(staged, exist_ok=True)
    path = os.path.join(staged, "update.json")
    with open(path, "w") as f:
        json.dump(doc, f)
    return path


# Electron's license and the notices of Chromium and what it carries (libffmpeg among them): build/package.mjs puts
# them into Contents/Resources (@electron/packager leaves them beside the app, out of the .dmg)
LICENSES = ("LICENSE.electron.txt", "LICENSES.chromium.html")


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


def electron_zip(staged, arch, cache, opener=None, os_name="darwin"):
    """The folder holding electron-v<V>-<os>-<arch>.zip, checked by its sha256 (the locked package's checksums).
    os_name: darwin for the app; linux only for the test that runs the e2e on a packaged app."""
    version, _ = electron_of(staged)
    folder = os.path.join(cache, "electron", version, arch if os_name == "darwin" else f"{os_name}-{arch}")
    release_asset(staged, f"electron-v{version}-{os_name}-{arch}.zip", folder, opener)
    return folder


def release_asset(staged, name, folder, opener=None):
    """A file of the locked Electron's GitHub release into folder, checked by its sha256 (the locked package's
    checksums: nothing unchecked goes in); its path."""
    opener = opener or urllib.request.urlopen
    version, sums = electron_of(staged)
    digest = sums.get(name)
    if not digest or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Refused(f"the electron package names no sum for {name}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if os.path.exists(path) and fetch.sha256(path) == digest:
        return path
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
    return path


# Electron's libffmpeg as its release builds it for apps that must not carry patented codecs: the free ones only
# (VP8/VP9, Opus, Vorbis, Theora, FLAC, WebM/Ogg — no H.264, no AAC), LGPL-2.1, in place of the one inside
# Electron Framework (built with proprietary_codecs). DMG spec §3, S3
FFMPEG = os.path.join("Contents", "Frameworks", "Electron Framework.framework", "Versions", "A", "Libraries",
                      "libffmpeg.dylib")
FFMPEG_NOTE = "LICENSE.ffmpeg.txt"


def free_ffmpeg(staged, arch, cache):
    """(libffmpeg.dylib of Electron's ffmpeg-v<V>-darwin-<arch>.zip, checked by the locked package's sum; its zip's name)."""
    import zipfile
    version, _ = electron_of(staged)
    name = f"ffmpeg-v{version}-darwin-{arch}.zip"
    z = release_asset(staged, name, os.path.join(cache, "electron", version, arch))
    out = os.path.join(os.path.dirname(z), f"libffmpeg-{arch}.dylib")
    try:
        with zipfile.ZipFile(z) as f:
            data = f.read("libffmpeg.dylib")
    except (zipfile.BadZipFile, KeyError) as e:
        raise Refused(f"{name}: no libffmpeg.dylib inside ({e})") from None
    with open(out, "wb") as f:
        f.write(data)
    return out, name


def swap_ffmpeg(app, staged, arch, cache, chromium=None):
    """The app's libffmpeg replaced by the free-codec build of its Electron, and its note beside the licenses: where it
    comes from, its license, where its source is and how a person replaces it. {zip, sha256} for the sheet."""
    lib, name = free_ffmpeg(staged, arch, cache)
    target = os.path.join(app, FFMPEG)
    if not os.path.isfile(target):
        raise Refused(f"no {FFMPEG} in the app: not Electron's layout")
    shutil.copy2(lib, target)
    version, _ = electron_of(staged)
    with open(os.path.join(app, "Contents", "Resources", FFMPEG_NOTE), "w", encoding="utf-8") as f:
        f.write(FFMPEG_TEXT.format(name=name, version=version, chromium=chromium or "of this Electron"))
    return {"zip": name, "sha256": fetch.sha256(target)}


FFMPEG_TEXT = """libffmpeg.dylib (Contents/Frameworks/Electron Framework.framework/Libraries)

This app carries FFmpeg as Electron builds it for apps without patented codecs: {name} of the Electron v{version}
release (https://github.com/electron/electron/releases/tag/v{version}) — the free codecs only (no H.264, no AAC).
FFmpeg is licensed under the GNU Lesser General Public License version 2.1; its notice is in LICENSES.chromium.html.

Source: the FFmpeg of Chromium {chromium} that Electron v{version} is built on —
https://chromium.googlesource.com/chromium/third_party/ffmpeg (the revision Chromium's DEPS names for that version).

To use a library of your own: put your libffmpeg.dylib in place of this one and sign the app again ad hoc, without
the hardened runtime: codesign --force --deep --sign - /Applications/Hub.app
"""


def node_json(staged, *args, timeout=600):
    """The JSON line build/package.mjs answers with; Refused when it answers none."""
    _, out, err = run([node(), os.path.join(staged, "build", "package.mjs"), *args], cwd=staged, timeout=timeout)
    lines = out.strip().splitlines()
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        raise Refused(f"package.mjs {args[0]}: no answer ({(err or out).strip()[-500:]})") from None


def plan(staged, mode, sign="developer-id"):
    """What this build must carry (build/package.mjs plan): fuses, entitlements per program, name, scheme, macOS.
    sign: how it is signed — an ad hoc build keeps its cookies without the Keychain (build/fuses.mjs)."""
    return node_json(staged, "plan", f"{mode}:{sign}")


def assemble(staged, out, arch, version, mode, zip_dir, icon=None, script=None, os_name="darwin", check=False,
             sign="developer-id"):
    """Hub.app (unsigned, fuses flipped) by package.mjs, with install/install.sh (script: its bytes, install_script)
    among its resources; its path. os_name linux: the same app for Linux, only for the e2e of a packaged app. sign: how
    desktop.py will sign it (the fuses differ)."""
    microphone = texts()["en"][MIC]
    extra = os.path.join(os.path.dirname(staged), f"extra-{os_name}-{arch}")
    shutil.rmtree(extra, ignore_errors=True)
    os.makedirs(os.path.join(extra, "install"))
    with open(os.path.join(extra, "install", "install.sh"), "wb") as f:
        f.write(script if script is not None else install_script()[0])
    job = {"dir": staged, "out": out, "arch": arch, "version": version, "build": version, "platform": os_name,
           "bundleId": bundle_of(check), "extra": [os.path.join(extra, "install")], "mode": mode, "sign": sign, "zipDir": zip_dir, "icon": icon, "microphone": microphone}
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


# --- signing (a Mac): desktop_sign.py — sign_order, sign, the checks of a signature; here the notarization by the
# App Store Connect key of the signing settings

def notarize(path, s, out_dir, label):
    """notarytool submit --wait with the settings' key; the submission's id, or Refused with Apple's log beside the
    sheet."""
    n = s["notary"]
    return desktop_sign.notarize(path, ["--key", os.path.expanduser(n["key"]), "--key-id", n["key_id"],
                                        "--issuer", n["issuer"]], out_dir, label)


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


def info_problems(info, want, version, check=False):
    """[problem] of Info.plist: the identifier, name, version and macOS of this build, its one scheme, the microphone's
    reason."""
    expect = {"CFBundleIdentifier": bundle_of(check), "CFBundleExecutable": NAME, "CFBundleName": NAME,
              "CFBundleShortVersionString": version, "LSMinimumSystemVersion": want["min_macos"]}
    bad = [f"Info.plist {k} is {info.get(k)!r}, not {v!r}" for k, v in expect.items() if info.get(k) != v]
    schemes = [s for t in info.get("CFBundleURLTypes", []) for s in t.get("CFBundleURLSchemes", [])]
    if schemes != [want["scheme"]]:
        bad.append(f"Info.plist names the schemes {schemes}, not [{want['scheme']!r}]")
    if not str(info.get("NSMicrophoneUsageDescription") or "").strip():
        bad.append("Info.plist has no reason for the microphone")
    return bad


def check_bundle(app, want, version, bound=False, check=False):
    """The checks no Mac is needed for: Info.plist, app.asar and its integrity, what the bundle must not hold.
    [problem]."""
    info = info_of(app)
    bad = info_problems(info, want, version, check)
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
    for name in LICENSES:   # MIT and Chromium's notices: kept in every copy — inside the app, not beside it
        p = os.path.join(res, name)
        if not os.path.isfile(p) or os.path.getsize(p) < 200:
            bad.append(f"no Contents/Resources/{name}: Electron's and Chromium's licenses go inside the app")
    if not os.path.isfile(os.path.join(res, FFMPEG_NOTE)):   # the free libffmpeg's origin, license and source
        bad.append(f"no Contents/Resources/{FFMPEG_NOTE}: the app's libffmpeg is not the free-codec build")
    if os.path.isdir(os.path.join(res, SEED)):
        bad += check_seed(res)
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
    elif bound and INSTALL_URL in data:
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


def check_budget(sizes, arch, budget_path=BUDGET):
    """[problem] of sizes over desktop/build/budget.json (its "mac-<arch>": {app, dmg, zip} in bytes)."""
    try:
        with open(budget_path) as f:
            budget = json.load(f).get(platform_of(arch)) or {}
    except (OSError, ValueError):
        return [f"no size budget in {budget_path}"]
    return [f"{k}: {sizes[k] / 1e6:.1f} MB over the budget of {v / 1e6:.1f} MB" for k, v in budget.items()
            if isinstance(v, int) and k in sizes and sizes[k] > v]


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


def with_seed(a, arch, app, work, part):
    """The first install's seed (spec §10.1): a second copy of the same app with Resources/seed — the .dmg's; the
    update's zip stays the lean one (Squirrel replaces the whole bundle: no seed in every update). Its path."""
    folder, doc = make_seed(work, a.seed_from, a.seed_tag, arch)
    seeded = os.path.join(work, f"app-{arch}-seed", NAME + ".app")
    shutil.rmtree(os.path.dirname(seeded), ignore_errors=True)
    os.makedirs(os.path.dirname(seeded))
    shutil.copytree(app, seeded, symlinks=True)
    shutil.copytree(folder, os.path.join(seeded, "Contents", "Resources", SEED), copy_function=place)
    bad = check_seed(os.path.join(seeded, "Contents", "Resources"))
    if bad:
        raise Refused(f"{platform_of(arch)}: " + "; ".join(bad))
    part["seed"] = doc
    return seeded


def sign_copy(a, arch, name, label, path, want, s, keychain, work, part):
    """One copy of the app signed, with the Developer ID notarized and stapled, then checked (its own sums and ids)."""
    part.setdefault("signed", {})[label] = sign(path, a.sign, work, want["entitlements"],
                                                keychain and keychain.identity, keychain)
    notarized = a.sign == "developer-id" and not a.no_notarize
    if notarized:
        part.setdefault("notarized", {})[f"app-{label}"] = notarize(
            make_zip(path, os.path.join(work, f"notary-{arch}-{label}.zip")), s, a.out, f"{name}-{label}.app")
        run(["xcrun", "stapler", "staple", path])
    bad = check_signature(path, a.sign, want["entitlements"], want["reasons"], s and s["team"])
    bad += check_gatekeeper(path) if notarized else []
    if bad:
        raise Refused(f"{platform_of(arch)} ({label}): " + "; ".join(bad))


def build_one(a, arch, staged, want, s, keychain, work):
    """One processor's app, zip and .dmg into a.out; its part of the sheet."""
    zip_dir = electron_zip(staged, arch, a.cache)
    out = os.path.join(work, f"app-{arch}")
    shutil.rmtree(out, ignore_errors=True)
    icon = os.path.join(work, "Hub.icns") if sys.platform == "darwin" else None
    if icon and not os.path.exists(icon):
        desktop_dmg.make_icon(icon)
    check = bool(a.only_hub)
    app = assemble(staged, out, arch, a.version, a.mode, zip_dir, icon, a.script, check=check, sign=a.sign)
    ffmpeg = swap_ffmpeg(app, staged, arch, a.cache, getattr(a, "chromium", None))   # before any signature
    got = fuses_of(staged, app)
    bad = check_bundle(app, want, a.version, a.bound, check=check) + check_fuses(got, want["fuses"])
    part = {"platform": platform_of(arch), "fuses": got, "ffmpeg": ffmpeg}
    if bad:
        raise Refused(f"{platform_of(arch)}: " + "; ".join(bad))
    seeded = with_seed(a, arch, app, work, part) if a.seed_from else None
    if a.assemble_only:
        size, files = tree(seeded or app)
        part.update({"app": {"disk": size, "files": files, "path": seeded or app}, "signed": None})
        return part
    name = base_name(a.version, arch, check)
    if a.kit:   # unsigned, for the Mac with the certificate: each copy zipped as it is (finish checks it came back so)
        for label, path in (("lean", app), ("seeded", seeded)):
            z = make_zip(path, os.path.join(a.out, f"{name}-{label}.unsigned.zip"))
            part.setdefault("kit", {})[label] = {**file_entry(z), "name": f"{name}-{label}", "file": os.path.basename(z),
                                                 "files": manifest(path)}
        return part
    copies = [("lean", app)] + ([("seeded", seeded)] if seeded else [])
    for label, path in copies:   # each copy signed, notarized, stapled and checked by itself (its own sums and ids)
        sign_copy(a, arch, name, label, path, want, s, keychain, work, part)
    if part.get("notarized"):
        part["notarized"]["app"] = part["notarized"]["app-lean"]   # the update's (upload.py reads "app")
    part["signed"] = part["signed"]["lean"] if not seeded else part["signed"]

    def sign_dmg(d):   # with the signing settings here: the .dmg signed, notarized and stapled too
        if a.sign != "developer-id":
            return
        keychain.unlock()
        run(["codesign", "--force", "--sign", keychain.identity, "--timestamp", *keychain.args(), d])
        if not a.no_notarize:
            part.setdefault("notarized", {})["dmg"] = notarize(d, s, a.out, name + ".dmg")
            run(["xcrun", "stapler", "staple", d])
            run(["xcrun", "stapler", "validate", d])
    return pack(a, arch, app, seeded, part, sign_dmg, check)


def pack(a, arch, app, seeded, part, sign_dmg=None, check=False):
    """The signed app's files into a.out: the update's zip (the lean copy), the .dmg (the seeded one), and with the
    Developer ID the zip's feed; their sizes against the budget. part: the platform's sheet, filled in."""
    name = base_name(a.version, arch, check)
    size, files = tree(seeded or app)
    # each against its own limit: the seeded app and .dmg, the lean app and zip (and a lean .dmg when there is no seed)
    sizes = {"app": size, "app_lean": tree(app)[0]} if seeded else {"app_lean": size}
    z = make_zip(app, os.path.join(a.out, name + ".zip"))
    part["zip"] = file_entry(z)
    sizes["zip"] = part["zip"]["size"]
    if a.sign == "developer-id" and not check:   # Squirrel.Mac replaces only a Developer ID app
        feed = os.path.join(a.out, name + ".feed.json")
        with open(feed, "w") as f:
            json.dump(feed_of(a.version, arch, a.repo), f, indent=1)
        part["feed"] = file_entry(feed)
    if not a.no_dmg:
        d = make_dmg(seeded or app, os.path.join(a.out, name + ".dmg"), a.cache, a.sign)
        if sign_dmg:
            sign_dmg(d)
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


def basic_input(a):
    """What any build needs: a version macOS compares, a GitHub repo, a kit's Team ID, a check build's stand-in list
    on this machine only, a Mac unless it only assembles. Stop (or Refused for the OS) otherwise."""
    if not VERSION.fullmatch(a.version):
        raise Stop(f"version {a.version!r}: X.Y.Z, numbers only (Squirrel.Mac and macOS compare it)")
    if not REPO_NAME.fullmatch(a.repo):
        raise Stop(f"--repo {a.repo!r}: <account>/<name> of GitHub")
    if a.kit:
        a.sign = "developer-id"   # what the kit's apps are built for: their fuses, their update
        if not re.fullmatch(r"[A-Z0-9]{10}", a.team or ""):
            raise Stop("kit: --team, the Team ID of the Developer ID that signs it (10 letters and digits)")
    if a.update_api and (not a.only_hub or not re.fullmatch(r"http://(127\.0\.0\.1|localhost)(:\d+)?/?", a.update_api)):
        raise Stop("--update-api: a check build's stand-in list of releases (with --only-hub), on this machine only")
    if sys.platform != "darwin" and not a.assemble_only:
        raise Refused("the app is signed and packed only on a Mac (codesign, ditto, hdiutil): elsewhere --assemble-only")


def people_input(a):
    """A build people get (Developer ID here, or a kit): a bound install.sh, release mode, made of the commit it names,
    a seed. Stop otherwise."""
    if getattr(a, "commit", None) and not re.fullmatch(r"[0-9a-f]{40}", a.commit):
        raise Stop("--commit: the core's commit, 40 hex digits")
    wrong = getattr(a, "commit", None) and claimed_elsewhere(a.commit)
    if wrong:
        raise Stop(wrong)
    if not a.bound:
        raise Stop("a Developer ID build goes to people: its install.sh needs the open build's pages (--pages)")
    if a.mode != "release":
        raise Stop("a Developer ID build goes to people: --mode release only (an e2e build keeps the inspector open)")
    changed = dirty()
    if changed is None or changed:
        raise Stop("a Developer ID build is made of the commit it names: "
                   + ("not a git checkout" if changed is None else "changed here: " + ", ".join(changed[:5])))
    if not a.seed_from:
        raise Stop("a Developer ID build goes to people as a self-contained .dmg: it needs its seed (--seed-from <the "
                   "factory's output of the release>)")


def only_hub_input(a, people):
    """--only-hub as a list of hub names (a check build's): never with a build people get."""
    a.only_hub = [n.strip() for n in (a.only_hub or "").split(",") if n.strip()] or None
    if a.only_hub and (people or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", n) for n in a.only_hub)):
        raise Stop("--only-hub: hub names (main, or an instance's), and a check build is never the Developer ID's")


def new_sheet(a, s, want, staged, electron):
    """The build's sheet before its platforms: what it is, of what, signed how, for which repo and pages."""
    return {"app": NAME, "version": a.version, "mode": a.mode, "sign": a.sign,
            "bundle_id": bundle_of(bool(a.only_hub)), "electron": electron, **chromium_of(staged, electron),
            **source_of(a), "built_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "team": (s and s["team"]) or (a.team if a.kit else None),
            "entitlements": want["entitlements"] if a.sign == "developer-id" else {},
            **({"only": a.only_hub} if a.only_hub else {}), "repo": a.repo,
            "install": {"bound": a.bound, **({"pages": a.pages.rstrip("/")} if a.pages else {})}, "builds": {}}


def build(a):
    """The build (and `kit`: the same apps for the Developer ID, left unsigned for the Mac with the certificate)."""
    basic_input(a)
    local = a.sign == "developer-id" and not a.assemble_only and not a.kit
    s = settings(a.signing, notarize=not a.no_notarize) if local else None
    a.script, a.bound = install_script(a.pages)
    people = s or a.kit
    if people:
        people_input(a)
    a.seed_tag = seed_tag(a.seed_from) if a.seed_from else None
    only_hub_input(a, people)
    os.makedirs(a.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hub-desktop-build-")
    keychain = None
    try:
        staged = stage(work, a.version, mode=a.mode, only=a.only_hub)
        update_into(staged, a.repo, a.sign, a.update_api and a.update_api.rstrip("/"))
        want = plan(staged, a.mode, a.sign)
        version, _ = electron_of(staged)
        if s:
            keychain = Keychain(s, work)
        sheet = new_sheet(a, s, want, staged, version)
        a.chromium = sheet.get("chromium")   # named in the note of the free libffmpeg (its source)
        for arch in a.arch:
            sheet["builds"][platform_of(arch)] = build_one(a, arch, staged, want, s, keychain, work)
        if a.kit:
            if a.launcher:
                sheet["launcher"] = launcher_kit(a, work)
            return write_kit(a, sheet, want)
        if not a.assemble_only:
            with open(os.path.join(a.out, sheet_name(a.version, bool(a.only_hub))), "w") as f:
                json.dump(sheet, f, ensure_ascii=False, indent=1)
        return sheet
    finally:
        if keychain:
            keychain.close()
        if not a.keep_work:
            shutil.rmtree(work, ignore_errors=True)


# --- the kit for the Mac with the certificate, and what comes back

def signature_part(rel):
    """What a signature adds to a bundle: _CodeSignature folders and the stapled ticket (Contents/CodeResources)."""
    parts = rel.split("/")
    return "_CodeSignature" in parts or parts[-1] == "CodeResources"


def manifest(app):
    """{path in the bundle: sha256, "macho" for a program (its signature is written into it), "-> target" for a
    link} — everything the app is but what a signature adds."""
    out = {}
    for d, dirs, names in os.walk(app):
        for n in sorted(dirs + names):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, app).replace(os.sep, "/")
            if signature_part(rel):
                continue
            if os.path.islink(p):
                out[rel] = "-> " + os.readlink(p)
            elif os.path.isfile(p):
                out[rel] = "macho" if desktop_sign.macho(p) else fetch.sha256(p)
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(d, x))]
    return out


LAUNCHER_ID = "com.hub-core"
LAUNCHER = desktop_sign.LAUNCHERS[LAUNCHER_ID]   # "Agents Hub": the team's launcher of the hub's service
LAUNCHER_KIT = "Agents-Hub-launcher"


def launcher_kit(a, work):
    """The team's launcher of the hub's service (an embed's deploy/mac/Agents Hub.app), built anew here by
    deploy/mac/app.py — the launcher of launcher.c for both processors, the icon of favicon.svg, ad hoc: the Mac with
    the certificate signs it with the kit's apps. Its kit entry (with the manifest finish checks it against)."""
    bundle = os.path.join(work, "launcher", LAUNCHER + ".app")
    os.makedirs(os.path.dirname(bundle), exist_ok=True)
    try:
        desktop_dmg.mac_app().build(bundle, "-", LAUNCHER_ID)
    except (subprocess.CalledProcessError, OSError, SystemExit) as e:   # clang, sips, iconutil, codesign
        raise Refused(f"{LAUNCHER}.app: deploy/mac/app.py build failed: {e}") from None
    if desktop_sign.bundle_id_of(bundle) != LAUNCHER_ID:
        raise Refused(f"{LAUNCHER}.app: built as {desktop_sign.bundle_id_of(bundle)!r}, not {LAUNCHER_ID}")
    z = make_zip(bundle, os.path.join(a.out, f"{LAUNCHER_KIT}.unsigned.zip"))
    return {**file_entry(z), "name": LAUNCHER_KIT, "file": os.path.basename(z), "bundle_id": LAUNCHER_ID,
            "files": manifest(bundle)}


def launcher_back(kit, sheet, signed, team, work):
    """The kit's launcher back signed: its zip as signed.json names it, every file but what the signature adds the
    kit's, Developer ID of the team with the runtime and no entitlements, notarized and stapled — what goes into the
    embed (deploy/mac/Agents Hub.app). Its signed.json entry with "path": the checked zip."""
    item = sheet["launcher"]
    back = next((x for x in (signed.get("launchers") or []) if isinstance(x, dict) and x.get("name") == item["name"]),
                None)
    path = signed_zip(kit, back)
    if not path:
        raise Refused(f"{item['name']}: no signed launcher of the kit in {kit}/signed")
    folder = os.path.join(work, item["name"])
    os.makedirs(folder)
    run(["ditto", "-x", "-k", path, folder])
    bundle = os.path.join(folder, LAUNCHER + ".app")
    now, then = (manifest(bundle) if os.path.isdir(bundle) else {}), item.get("files") or {}
    changed = sorted(p for p in set(now) | set(then) if now.get(p) != then.get(p))
    bad = [f"not the kit's launcher ({len(changed)} files differ: {', '.join(changed[:3])})"] if changed else \
        check_signature(bundle, "developer-id", {}, {}, team) + check_gatekeeper(bundle)
    if bad:
        raise Refused(f"{item['name']}: " + "; ".join(bad))
    return {**back, "path": path}


def write_kit(a, sheet, want):
    """kit.json beside the unsigned zips, and desktop_sign.py as sign.py: all the Mac with the certificate needs. A
    copy of kit.json stays here, beside the kit (<kit>.receipt.json): what finish checks the returned apps against is
    never a file that travelled with them."""
    apps = [{k: v[k] for k in ("name", "file", "size", "sha256")}
            for part in sheet["builds"].values() for v in part["kit"].values()]
    launchers = [{k: v for k, v in sheet["launcher"].items() if k != "files"}] if sheet.get("launcher") else []
    doc = {"v": 1, "app": NAME, "version": a.version, "bundle_id": sheet["bundle_id"], "team": a.team, "repo": a.repo,
           "commit": sheet["commit"], "entitlements": want["entitlements"], "reasons": want["reasons"],
           "fuses": want["fuses"], "apps": apps, "launchers": launchers, "sheet": sheet}
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, desktop_sign.KIT), "w") as f:
        f.write(text)
    with open(receipt_of(a.out), "w") as f:
        f.write(text)
    shutil.copy2(os.path.join(HERE, "desktop_sign.py"), os.path.join(a.out, "sign.py"))
    return sheet


def receipt_of(kit):
    return os.path.abspath(kit).rstrip(os.sep) + ".receipt.json"


def finish(a):
    """`finish <kit>`: the apps the Mac with the certificate signed (<kit>/signed/), checked against the kit, made into
    the .dmg, the zip and its feed — the release's files, in a.out."""
    if sys.platform != "darwin":
        raise Refused("finish packs on a Mac (ditto, hdiutil, codesign, spctl)")
    kit = os.path.abspath(a.kit_dir)
    if not re.fullmatch(r"[A-Z0-9]{10}", a.team or ""):
        raise Stop("finish: --team, the Team ID the release must be signed with (10 letters and digits)")
    doc, signed, sheet, parts = kit_back(kit, a.team)
    # the feed names the zip on the release of the repo the apps read (update.json): the kit's, never another
    a.version, a.repo, a.sign, a.mode = doc["version"], doc["repo"], "developer-id", "release"
    got = {x.get("name"): x for x in signed.get("apps", []) if isinstance(x, dict)} if isinstance(signed, dict) else {}
    os.makedirs(a.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hub-desktop-finish-")
    try:
        # what a release must carry is this source's own (build/fuses.mjs), not the kit's word
        staged = stage(work, a.version)
        want = plan(staged, "release", "developer-id")
        # every signed bundle of the kit is taken and checked before any release file is written into a.out
        taken = {plat: {label: take_signed(kit, item, got.get(item["name"]), work, staged, want, a,
                                           sheet["builds"][plat], label)
                        for label, item in (("lean", lean), ("seeded", seeded))}
                 for plat, (arch, lean, seeded) in parts.items()}
        # the team's launcher signed with the kit: a file for the embed, not of the release; checked now, put into
        # a.out only once the release's files are made
        back = launcher_back(kit, sheet, signed if isinstance(signed, dict) else {}, a.team, work) \
            if sheet.get("launcher") else None
        for plat, (arch, _, _) in parts.items():
            part, apps = sheet["builds"][plat], taken[plat]
            part["notarized"]["app"] = part["notarized"]["app-lean"]
            part.pop("kit")
            pack(a, arch, apps["lean"], apps["seeded"], part)
        if back:
            shutil.copy2(back["path"], os.path.join(a.out, back["name"] + ".signed.zip"))
            sheet["launcher"] = {"name": back["name"] + ".signed.zip", "size": back["size"], "sha256": back["sha256"],
                                 "notarized": back.get("notarized")}
        sheet.update({"sign": "developer-id", "team": a.team, "signed_at": datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "dmg_signed": False})
        with open(os.path.join(a.out, sheet_name(a.version)), "w") as f:
            json.dump(sheet, f, ensure_ascii=False, indent=1)
        return sheet
    finally:
        shutil.rmtree(work, ignore_errors=True)


def kit_back(kit, team):
    """(kit.json's document, signed.json's, the build's sheet, {platform: (arch, lean entry, seeded entry)}) of a kit
    that came back signed: kit.json must be the bytes of the receipt that stayed here, of the team given."""
    # what the returned apps are checked against stayed here: the receipt kit wrote beside the kit, never kit.json
    # that travelled with them (the same bytes, or the kit was changed on its way)
    try:
        with open(receipt_of(kit), "rb") as f:
            receipt = f.read()
        with open(os.path.join(kit, desktop_sign.KIT), "rb") as f:
            travelled = f.read()
        doc = desktop_sign.read_kit(kit)
        with open(os.path.join(kit, desktop_sign.SIGNED, "signed.json")) as f:
            signed = json.load(f)
    except desktop_sign.Refused as e:
        raise Stop(str(e)) from None
    except (OSError, ValueError) as e:
        raise Stop(f"{kit}: no receipt of kit here, or no signed/signed.json of sign.py ({e})") from None
    if receipt != travelled:
        raise Refused(f"{kit}/kit.json is not the kit made here ({receipt_of(kit)}): it was changed on its way")
    if doc["team"] != team:
        raise Refused(f"the kit names the team {doc['team']}, not {team}")
    try:
        sheet = doc["sheet"]
        parts = {plat: (plat.removeprefix("mac-"), part["kit"]["lean"], part["kit"]["seeded"])
                 for plat, part in sheet["builds"].items()}
        if not parts or set(parts) - {platform_of(x) for x in ARCHES} or not REPO_NAME.fullmatch(doc["repo"]):
            raise TypeError(sheet["builds"])
    except (KeyError, TypeError, AttributeError):
        raise Stop(f"{kit}: kit.json is not a kit of desktop.py") from None
    return doc, signed, sheet, parts


def signed_zip(kit, back):
    """The signed zip signed.json names for an app of the kit (its file in <kit>/signed/, its size and sha256), or
    None."""
    name = back.get("file") if back else None
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*\.signed\.zip", name):
        return None
    path = os.path.join(kit, desktop_sign.SIGNED, name)
    ok = os.path.isfile(path) and os.path.getsize(path) == back.get("size") and fetch.sha256(path) == back.get("sha256")
    return path if ok else None


def take_signed(kit, item, back, work, staged, want, a, part, label):
    """One app of the kit back signed: its zip as signed.json names it, unpacked, checked against the kit (signed_back)
    and this source's fuses; its notarization noted in part. The app's path."""
    path = signed_zip(kit, back)
    if not path:
        raise Refused(f"{item['name']}: no signed app of the kit in {kit}/signed (or not the one signed.json names)")
    folder = os.path.join(work, item["name"])
    os.makedirs(folder)
    run(["ditto", "-x", "-k", path, folder])
    app = os.path.join(folder, NAME + ".app")
    bad = signed_back(app, item, want, a.team, a.version) or check_fuses(fuses_of(staged, app), want["fuses"])
    if bad:
        raise Refused(f"{item['name']}: " + "; ".join(bad))
    part.setdefault("notarized", {})[f"app-{label}"] = back.get("notarized")
    return app


def signed_back(app, item, want, team, version):
    """[problem] of a signed app against the kit's unsigned one: every file the same but what a signature adds (a
    program by its path: its signature is written into it), a release's bundle (Info.plist, app.asar against its
    integrity, the seed, the bound install.sh), every program signed with the Developer ID of the team with the
    hardened runtime and this source's entitlements, notarized and stapled (Gatekeeper's verdict, stapler validate)."""
    if not os.path.isdir(app):
        return [f"no {NAME}.app in the signed zip"]
    now, then = manifest(app), item.get("files") or {}
    changed = sorted(p for p in set(now) | set(then) if now.get(p) != then.get(p))
    if changed:
        return [f"not the kit's app — another app came back ({len(changed)} files differ: {', '.join(changed[:3])})"]
    bad = check_bundle(app, want, version, bound=True)
    if bad:
        return bad
    return check_signature(app, "developer-id", want["entitlements"], want["reasons"], team) + check_gatekeeper(app)


def commit():
    return git_rev("HEAD")


def git_rev(what):
    try:
        r = subprocess.run(["git", "-C", REPO, "rev-parse", what], capture_output=True, text=True, timeout=30)
        return (r.stdout.strip() or None) if r.returncode == 0 else None
    except OSError:
        return None


def claimed_elsewhere(sha):
    """kit --commit names the core's commit of an archive's one-commit repo (the Mac bridge's), which has no such
    commit. A checkout that has it is built of HEAD: there --commit must be HEAD; one without it must be such an
    archive — a single commit of no parent (else a mistyped or unfetched commit would be named). -> a refusal, or None."""
    if not git_rev(f"{sha}^{{commit}}"):
        if git_rev("HEAD^"):
            return (f"--commit {sha[:12]}: no such commit here, and this checkout is no archive of one (its HEAD has a "
                    "parent) — the build would name a commit it is not made of")
        return None
    head = commit()
    if head == sha:
        return None
    return (f"--commit {sha[:12]}: this checkout has that commit but is at {(head or '?')[:12]} — the build would name "
            "a commit it is not made of")


def source_of(a):
    """The sheet's commit (--commit's, else HEAD) and the tree it was built of (HEAD's: with --commit, the archive's
    one commit — `git rev-parse <that commit>^{tree}` where it was made tells it was this one)."""
    return {"commit": getattr(a, "commit", None) or commit(), "tree": git_rev("HEAD^{tree}")}


# what goes into the app: a build people get is made of the commit it names, nothing changed beside it
BUILT_FROM = ("desktop", os.path.join("deploy", "oneline", "install.sh"), "i18n", os.path.join("tools", "package"),
              os.path.join("deploy", "mac", "app.py"), os.path.join("modules", "web", "favicon.svg"))   # the icon


def dirty():
    """[path] changed in the working copy against HEAD among what goes into the app (None: not a git checkout)."""
    try:
        r = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--untracked-files=no", "--", *BUILT_FROM],
                           capture_output=True, text=True, timeout=60)
    except OSError:
        return None
    return [line[3:] for line in r.stdout.splitlines() if line.strip()] if r.returncode == 0 else None


def check(a):
    """`check <Hub.app>`: every check of step 7 on a built app."""
    app = os.path.abspath(a.app)
    # the team: --team (a release finish made: no signing settings on this Mac), else the signing settings'
    s = {"team": a.team} if a.sign == "developer-id" and a.team else \
        settings(a.signing, notarize=False) if a.sign == "developer-id" else None
    work = tempfile.mkdtemp(prefix="hub-desktop-check-")
    try:
        staged = stage(work, a.version)
        want = plan(staged, a.mode, a.sign)
        bad = check_bundle(app, want, a.version, a.sign == "developer-id") + \
            check_fuses(fuses_of(staged, app), want["fuses"])
        if sys.platform == "darwin":
            bad += check_signature(app, a.sign, want["entitlements"], want["reasons"], s and s["team"])
            if a.sign == "developer-id":
                bad += check_gatekeeper(app)
        return bad
    finally:
        shutil.rmtree(work, ignore_errors=True)


def parser(cmd):
    """The arguments of the build (cmd None), `kit`, `finish` or `check`."""
    ap = argparse.ArgumentParser(prog="desktop.py", description=__doc__.split("\n\n")[0])
    if cmd:
        ap.add_argument("cmd")
    if cmd == "check":
        ap.add_argument("app")
        ap.add_argument("--team", help="the Team ID of a Developer ID app (else the signing settings')")
    elif cmd == "finish":
        ap.add_argument("kit_dir")
        ap.add_argument("--out", required=True)
        ap.add_argument("--cache", default=os.path.join(os.path.expanduser("~"), ".cache", "hub-package"))
        ap.add_argument("--team", help="the Team ID the release must be signed with")
    else:
        ap.add_argument("--out", required=True)
        ap.add_argument("--arch", default=",".join(ARCHES))
        ap.add_argument("--cache", default=os.path.join(os.path.expanduser("~"), ".cache", "hub-package"))
        ap.add_argument("--keep-work", action="store_true")
        ap.add_argument("--pages", help="the open build's pages, written into its install.sh")
        ap.add_argument("--repo", default=REPO_DEFAULT, help="the GitHub repository of the app's releases")
        ap.add_argument("--seed-from", help="tools/package/factory.py's output of the release (--flavor open): its "
                                            "environments go into the .dmg's app as the first install's seed (an "
                                            "environment that carries Claude Code, Chrome, ffmpeg or git is refused)")
        if cmd == "kit":
            ap.add_argument("--team", help="the Team ID of the Developer ID that will sign the kit")
            ap.add_argument("--launcher", action="store_true", help="the team's launcher of the hub's service (an "
                                                                     "embed's deploy/mac/Agents Hub.app) built anew "
                                                                     "and signed with the kit")
            ap.add_argument("--commit", help="the core's commit this tree is of (40 hex), when the tree is an archive "
                                             "of it (the Mac bridge makes one commit of its own): the kit names it")
        else:
            ap.add_argument("--no-dmg", action="store_true")
            ap.add_argument("--no-notarize", action="store_true")
            ap.add_argument("--assemble-only", action="store_true")
            ap.add_argument("--only-hub", help="a check build for a machine with other hubs (a person's own): the "
                                               "hubs it may see, by name (main, or an instance's: hubapp), "
                                               "comma-separated; any other hub there is neither read nor asked")
            ap.add_argument("--update-api", help="a check build's stand-in list of releases (http on this machine)")
    if cmd != "finish":
        ap.add_argument("--mode", choices=("release", "e2e"), default="release")
        ap.add_argument("--sign", choices=("adhoc", "developer-id"), default="adhoc")
        ap.add_argument("--signing", default=SIGNING)
        ap.add_argument("--version")
    return ap


def print_kit(a, sheet):
    """What `kit` made, with the sums the card of the Mac with the certificate carries, and the next steps."""
    files = [x for part in sheet["builds"].values() for x in part["kit"].values()] + \
        ([sheet["launcher"]] if sheet.get("launcher") else [])
    print("\n".join(f"{x['file']} {x['size'] / 1e6:.1f} MB" for x in files))
    with open(os.path.join(a.out, desktop_sign.KIT), "rb") as f:
        kit_sum = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(a.out, "sign.py"), "rb") as f:
        sign_sum = hashlib.sha256(f.read()).hexdigest()
    print(f"kit: {a.out} (commit {sheet['commit']}; kit.json sha256 {kit_sum}; sign.py sha256 {sign_sum}) — on the "
          f"Mac with the certificate: python3 sign.py <this folder> --team {a.team} --notary-profile <profile>; then "
          f"`desktop.py finish <this folder> --team {a.team} --out DIR` here (the receipt {receipt_of(a.out)} "
          "stays here)")


def print_built(a, sheet, cmd):
    """A line a platform: the app's size, its zip, .dmg and feed, how it is signed; then the sheet's path."""
    for plat, part in sheet["builds"].items():
        line = f"{plat}: app {part['app']['disk'] / 1e6:.1f} MB, {part['app']['files']} files"
        line += "".join(f"; {part[k]['name']} {part[k]['size'] / 1e6:.1f} MB" for k in ("zip", "dmg", "feed")
                        if part.get(k))
        print(line + (f"; signed {sheet['sign']}" if part.get("signed") or cmd == "finish"
                      else "; unsigned (assembled only)"))
    if not a.assemble_only:
        print(f"sheet: {os.path.join(a.out, sheet_name(a.version, bool(a.only_hub)))}")


def with_defaults(a, cmd):
    """The arguments a command has not, at their defaults (one namespace for build, kit, finish and check)."""
    for k, v in (("kit", cmd == "kit"), ("no_dmg", False), ("no_notarize", False), ("assemble_only", False),
                 ("only_hub", None), ("update_api", None), ("team", None), ("mode", "release"), ("version", None),
                 ("launcher", False)):
        if not hasattr(a, k):
            setattr(a, k, v)
    a.version = a.version or package_version()
    return a


def arches(a):
    """--arch as a list of ARCHES; Stop for another."""
    a.arch = [x.strip() for x in a.arch.split(",") if x.strip()]
    if not a.arch or set(a.arch) - set(ARCHES):
        raise Stop(f"--arch: of {', '.join(ARCHES)}")
    return a


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv[:1] in (["check"], ["kit"], ["finish"]) else None
    a = with_defaults(parser(cmd).parse_args(argv), cmd)
    try:
        if cmd == "check":
            bad = check(a)
            print("\n".join(bad) if bad else f"{a.app}: every check passed")
            return 1 if bad else 0
        a.out = os.path.abspath(a.out)
        sheet = finish(a) if cmd == "finish" else build(arches(a))
    except Stop as e:
        print(f"desktop.py: {e}", file=sys.stderr)
        return 2
    except (Refused, desktop_sign.Refused) as e:
        print(f"desktop.py: REFUSED: {e}", file=sys.stderr)
        return 1
    if a.kit:
        print_kit(a, sheet)
    else:
        print_built(a, sheet, cmd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
