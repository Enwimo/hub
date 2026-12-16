"""The Developer ID signature of the desktop app (spec of the Mac app §10.1), in one file of the stdlib alone: the Mac
that holds the certificate runs it on a kit of unsigned apps and gives back the signed ones — nothing else of the
repository is needed there. tools/package/desktop.py imports the same functions for a build on a Mac that holds the
certificate itself, and checks what comes back (`desktop.py finish`).

  python3 sign.py <kit> --team <TEAM> --notary-profile <profile> [--identity "Developer ID Application: <name> (<TEAM>)"]
  python3 sign.py <folder> --dmg --team <TEAM> --notary-profile <profile>     the release's .dmg files (if ever needed)

<kit> is the folder `desktop.py kit` made: kit.json, the unsigned apps as zips (ditto) and this file as sign.py; it may
carry the team's launcher of the hub's service too (LAUNCHERS: signed the same way, with no entitlements). --team is
the signer's own Team ID: a kit naming another is refused (the App Store Connect key may stand for the profile:
--notary-key, --notary-key-id, --notary-issuer). Before the certificate is touched every zip is checked and unpacked
— the sizes and sha256 kit.json names, the bundle's name and identifier (the desktop app's only, or a launcher of
LAUNCHERS) — then for each bundle, on the first failure it stops and says why:
1. the zip is the one kit.json names (size and sha256), unpacked by ditto;
2. every program and bundle signed from the inside out (the app last) with the Developer ID of the kit's Team ID,
   the hardened runtime, a secure timestamp and exactly the entitlements kit.json names for its role; Resources/seed
   is data, never signed;
3. codesign --verify --deep --strict, then notarization — `xcrun notarytool submit --keychain-profile <profile> --wait`
   (the profile `notarytool store-credentials` keeps in this account's keychain; Apple's log beside the result on a
   refusal) — and the ticket stapled to the app;
4. Gatekeeper's verdict (spctl: "Notarized Developer ID") and stapler validate;
5. the signed app zipped again by ditto into <kit>/signed/<name>.signed.zip.
Then <kit>/signed/signed.json: each app's zip with its size and sha256 and the notarization's id. Without --identity
the one valid Developer ID Application identity of the kit's Team ID in this account's keychains is used (none or two —
refused, naming them). Codes: 0 — every app signed, notarized and checked; 1 — refused (the reason is printed);
2 — wrong input. Nothing leaves the Mac but the notarization's upload to Apple."""
import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "Hub"
BUNDLE_ID = "com.icons8.hub.desktop"   # the one app this signer signs (a check build's .check is never signed so)
# the team's launcher of the hub's service (deploy/mac/app.py, embed/<name>/deploy/mac/): a kit may carry it too, by
# its identifier and its bundle's name; it is signed with no entitlements
LAUNCHERS = {"com.hub-core": "Agents Hub"}
SEED = "seed"
# a release's .dmg (desktop.py base_name): what --dmg takes
DMG_NAME = re.compile(r"Hub-(\d+\.\d+\.\d+)-mac-(arm64|x64)\.dmg")
NOTARY_WAIT = "2h"
# the Mach-O magic numbers, kept here (as core/appcode.MACHO): this file is copied alone to the Mac that signs
MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"\xca\xfe\xba\xbf"}
# the entitlements this signer ever gives, whatever a kit asks (desktop/build/fuses.mjs ENTITLEMENTS, each with its
# reason there): a kit asking for another one is refused before the certificate is touched
ALLOWED = {"app": ("com.apple.security.cs.allow-jit", "com.apple.security.device.audio-input"),
           "Helper (Renderer)": ("com.apple.security.cs.allow-jit",),
           "Helper (GPU)": ("com.apple.security.cs.allow-jit",)}


class Refused(Exception):
    """A step failed: code 1, the reason printed."""


def run(cmd, timeout=3600, check=True):
    """(code, stdout, stderr); Refused on a failure when check — with what the program said."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except OSError as e:
        raise Refused(f"{os.path.basename(cmd[0])} cannot start here: {e.strerror or e}") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"{os.path.basename(cmd[0])} {' '.join(cmd[1:3])}: no answer in {timeout} s") from None
    if check and r.returncode:
        raise Refused(f"{os.path.basename(cmd[0])} {' '.join(cmd[1:3])}: {(r.stderr or r.stdout).strip()[-1500:]}")
    return r.returncode, r.stdout, r.stderr


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --- what is signed, in which order, with what

def macho(path):
    """A Mach-O file (thin or fat); a Java class shares the fat magic — its next word is a version, not a count."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return False
    if head[:4] in MAGIC:
        return True
    return head[:4] == b"\xca\xfe\xba\xbe" and 0 < int.from_bytes(head[4:8], "big") < 30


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
    """Which entry of the entitlements by role a program or bundle is: "app", "Helper (Renderer)", … or None."""
    base = os.path.basename(path)
    if base == NAME + ".app":
        return "app"
    if base.startswith(NAME + " Helper") and base.endswith(".app"):
        return base[len(NAME) + 1:-4]
    return None


def sign_order(app):
    """[path] to sign, deepest first: every Mach-O that is not a bundle's main program, each nested bundle after its
    insides, the app last. Links are never signed (codesign follows the bundle's own). Resources/seed is data the app
    carries, not its code: the environment's archive is a file the install checks by its sha256 (and it may be a link
    to the factory's checked output — a signature written into it would change it)."""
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
            if not os.path.islink(p) and macho(p) and not bundle_main(os.path.relpath(p, os.path.dirname(app))):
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


def find_identity(name=None, team=None, keychain=None):
    """The SHA-1 of the one valid code signing identity named so — or, without a name, the one Developer ID Application
    of the team (in the keychain given, else the account's). Never another one of the same name (an expired one next to
    its renewal)."""
    _, out, _ = run(["security", "find-identity", "-v", "-p", "codesigning", *([keychain] if keychain else [])])
    rows = re.findall(r'^\s*\d+\)\s+([0-9A-F]{40})\s+"(.*)"\s*$', out, re.M)
    if name:
        found = sorted({h for h, n in rows if n == name})
    else:
        found = sorted({h for h, n in rows if n.startswith("Developer ID Application:") and n.endswith(f"({team})")})
    if len(found) != 1:
        _, every, _ = run(["security", "find-identity", "-p", "codesigning", *([keychain] if keychain else [])],
                          check=False)
        label = repr(name) if name else f"Developer ID Application of {team}"
        why = re.findall(r'"' + re.escape(name) + r'"\s*\(([^)]*)\)', every) if name else []
        raise Refused(f"Developer ID: {len(found)} valid identities named {label}" +
                      (f" ({', '.join(sorted(set(why)))}: its chain to Apple is not complete here — the Developer "
                       "ID intermediate certificate of Apple's certificate authority is missing)" if why else ""))
    return found[0]


def sign(app, how, work, signed_with, identity=None, keychain=None):
    """Sign every item of sign_order; [{path, entitlements}] of what was signed. keychain: the build's own (desktop.py
    Keychain: unlock(), args()), or None — the account's."""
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


# --- the checks of a signed app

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
        got = plistlib.loads(xml.encode()) if xml.strip() else {}
        # a key is granted by true only: any other value is named with it, so it never passes for the key itself
        ents = sorted(k if v is True else f"{k}={v!r}" for k, v in got.items())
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


def notarize(path, auth, out_dir, label):
    """notarytool submit --wait — auth: ["--keychain-profile", P] or the App Store Connect key's arguments; the
    submission's id, or Refused with Apple's log written beside the result."""
    _, out, err = run(["xcrun", "notarytool", "submit", path, *auth, "--wait", "--timeout", NOTARY_WAIT,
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
            _, log, _ = run(["xcrun", "notarytool", "log", sid, *auth], timeout=600, check=False)
            with open(os.path.join(out_dir, f"notary-{label}-{sid}.json"), "w") as f:
                f.write(log)
        raise Refused(f"notarization of {label}: {status or 'no status'} (id {sid}) — Apple's log beside the result")
    return sid


def zip_app(app, target):
    if os.path.exists(target):
        os.unlink(target)
    run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, target])
    return target


# --- the kit

KIT = "kit.json"
SIGNED = "signed"


class BadKit(Refused):
    """Not a kit of desktop.py: code 2."""


def kit_app(x):
    """An app entry of kit.json: {name, file: <name>.unsigned.zip, size, sha256}."""
    name = x.get("name") if isinstance(x, dict) else None
    return isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,99}", name) is not None and \
        x.get("file") == f"{name}.unsigned.zip" and isinstance(x.get("size"), int) and \
        re.fullmatch(r"[0-9a-f]{64}", str(x.get("sha256"))) is not None


def kit_shape(doc):
    """kit.json's document has the form desktop.py kit writes."""
    if not isinstance(doc, dict) or doc.get("v") != 1:
        return False
    if not re.fullmatch(r"[A-Z0-9]{10}", str(doc.get("team"))) or not re.fullmatch(r"\d+\.\d+\.\d+", str(doc.get("version"))):
        return False
    ent = doc.get("entitlements")
    if not isinstance(ent, dict) or not isinstance(doc.get("reasons"), dict) or \
            not all(isinstance(v, list) for v in ent.values()):
        return False
    if not kit_launchers(doc.get("launchers", [])):
        return False
    if not isinstance(doc.get("apps"), list) or not doc["apps"] or not all(kit_app(x) for x in doc["apps"]):
        return False
    names = [x["name"] for x in doc["apps"] + doc.get("launchers", [])]
    return len(names) == len(set(names))   # each unpacks into a folder of its name


def kit_launchers(launchers):
    """kit.json's launchers: entries of kit_app, each a launcher this signer knows (LAUNCHERS)."""
    return isinstance(launchers, list) and all(kit_app(x) and LAUNCHERS.get(x.get("bundle_id")) for x in launchers)


def read_kit(kit):
    """kit.json, checked: {v, version, bundle_id, team, entitlements, reasons, apps: [{name, file, size, sha256}]};
    BadKit otherwise — and for a kit asking for an entitlement off ALLOWED."""
    try:
        with open(os.path.join(kit, KIT)) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise BadKit(f"{kit}: no kit.json of desktop.py kit ({e})") from None
    if not kit_shape(doc):
        raise BadKit(f"{kit}: kit.json is not a kit of desktop.py")
    over = sorted(f"{r}: {e}" for r, names in doc["entitlements"].items() for e in names if e not in ALLOWED.get(r, ()))
    if over:
        raise BadKit(f"{kit}: kit.json asks for entitlements this signer never gives: {', '.join(map(str, over))}")
    return doc


def auth_of(profile):
    """notarytool's sign-in: a keychain profile's name, or the App Store Connect key's arguments as they are."""
    return ["--keychain-profile", profile] if isinstance(profile, str) else list(profile)


def bundle_id_of(app):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def unpack_kit(kit, doc, work):
    """{name: unpacked app} of every app of the kit, each checked before any is signed: the zip kit.json names (size and
    sha256), Hub.app inside, the desktop app's identifier. Refused on the first that is not — nothing signed then."""
    if doc.get("bundle_id", BUNDLE_ID) != BUNDLE_ID:
        raise BadKit(f"{kit}: kit.json names the app {doc.get('bundle_id')!r}: this signer signs {BUNDLE_ID} only")
    got = {item["name"]: unpack_one(kit, item, work, NAME, BUNDLE_ID) for item in doc["apps"]}
    for item in doc.get("launchers", []):
        got[item["name"]] = unpack_one(kit, item, work, LAUNCHERS[item["bundle_id"]], item["bundle_id"])
    return got


def unpack_one(kit, item, work, name, bundle_id):
    """One zip of the kit, checked by kit.json's size and sha256, unpacked; its <name>.app of that identifier."""
    src = os.path.join(kit, item["file"])
    if not os.path.isfile(src) or os.path.getsize(src) != item["size"] or sha256(src) != item["sha256"]:
        raise Refused(f"{item['file']}: not the file kit.json names (size or sha256)")
    folder = os.path.join(work, item["name"])
    os.makedirs(folder)
    run(["ditto", "-x", "-k", src, folder])
    bundle = os.path.join(folder, name + ".app")
    if not os.path.isdir(bundle):
        raise Refused(f"{item['file']}: no {name}.app inside")
    if bundle_id_of(bundle) != bundle_id:
        raise Refused(f"{item['file']}: the bundle is {bundle_id_of(bundle)!r}, this signer signs {bundle_id} there")
    return bundle


def sign_one(item, bundle, signed_with, reasons, team, identity, profile, out, work):
    """One bundle of the kit signed, checked, notarized, stapled and checked by Gatekeeper; its signed.json entry."""
    print(f"{item['name']}: signing", flush=True)
    sign(bundle, "developer-id", work, signed_with, identity)
    bad = check_signature(bundle, "developer-id", signed_with, reasons, team)
    if bad:
        raise Refused(f"{item['name']}: " + "; ".join(bad))
    print(f"{item['name']}: notarizing (Apple answers in minutes, sometimes longer)", flush=True)
    sid = notarize(zip_app(bundle, os.path.join(work, item["name"] + ".notary.zip")), auth_of(profile), out, item["name"])
    run(["xcrun", "stapler", "staple", bundle])
    bad = check_gatekeeper(bundle)
    if bad:
        raise Refused(f"{item['name']}: " + "; ".join(bad))
    target = zip_app(bundle, os.path.join(out, item["name"] + ".signed.zip"))
    print(f"{item['name']}: signed, notarized and stapled", flush=True)
    return {"name": item["name"], "file": os.path.basename(target), "size": os.path.getsize(target),
            "sha256": sha256(target), "notarized": sid}


def sign_kit(kit, profile, identity_name=None, keep=False, team=None):
    """Sign, notarize, staple and check every app of the kit; signed.json's document. profile: notarytool's sign-in
    (auth_of); team: the Team ID this signer signs for — the kit must name the same (sign.py's --team, required there;
    None only for a caller that already holds the kit's team). Every app is checked before the certificate is touched."""
    doc = read_kit(kit)
    if team and doc["team"] != team:
        raise BadKit(f"{kit}: kit.json names the team {doc['team']}, this signer signs for {team}")
    out = os.path.join(kit, SIGNED)
    work = tempfile.mkdtemp(prefix="hub-desktop-sign-")
    done = {"v": 1, "version": doc.get("version"), "team": doc["team"], "apps": [], "launchers": []}
    try:
        bundles = unpack_kit(kit, doc, work)
        os.makedirs(out, exist_ok=True)
        identity = find_identity(identity_name, doc["team"])
        for item in doc["apps"]:
            done["apps"].append(sign_one(item, bundles[item["name"]], doc["entitlements"], doc["reasons"], doc["team"],
                                         identity, profile, out, work))
        for item in doc.get("launchers", []):   # the service's launcher: no entitlements at all
            done["launchers"].append(sign_one(item, bundles[item["name"]], {}, {}, doc["team"], identity, profile,
                                              out, work))
        with open(os.path.join(out, "signed.json"), "w") as f:
            json.dump(done, f, indent=1)
        return done
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


# --- the .dmg: signed, notarized and stapled once the app inside it is (desktop.py finish made it of that app)

def app_of_team(app, team):
    """[problem] of an app inside a .dmg: the desktop app's identifier, every program signed with the Developer ID of
    the team under the hardened runtime, its notarization ticket stapled."""
    bad = [] if bundle_id_of(app) == BUNDLE_ID else [f"the app is {bundle_id_of(app)!r}, not {BUNDLE_ID}"]
    code, _, err = run(["codesign", "--verify", "--deep", "--strict", app], check=False)
    if code:
        bad.append(f"codesign --verify: {err.strip()[-300:]}")
    got = codesign_info(app)
    if got["signature"] != "developer-id" or got["team"] != team or not got["runtime"]:
        bad.append(f"signed {got['signature']} of team {got['team']}, not the Developer ID of {team} with the runtime")
    code, out, err = run(["xcrun", "stapler", "validate", app], check=False)
    if code:
        bad.append(f"no stapled ticket: {(out + err).strip()[-300:]}")
    return bad


def dmg_problems(dmg, team, work):
    """[problem] of a .dmg given to sign: a release's name, and inside it nothing but one Hub.app of the team (an
    Applications link and hidden files of the image's look beside it)."""
    named = DMG_NAME.fullmatch(os.path.basename(dmg))
    if not named:
        return [f"{os.path.basename(dmg)}: not the name of a release's .dmg"]
    mount = tempfile.mkdtemp(prefix="dmg-", dir=work)
    run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-mountpoint", mount, dmg])
    try:
        bad = dmg_layout(mount)
        app = os.path.join(mount, NAME + ".app")
        if not bad and app_version(app) != named.group(1):
            bad = [f"the app inside is {app_version(app)!r}, the image is named {named.group(1)}"]
        bad = bad or app_of_team(app, team)
        return [f"{os.path.basename(dmg)}: {b}" for b in bad]
    finally:
        run(["hdiutil", "detach", mount], check=False)


# what a release image holds beside Hub.app: dmgbuild's look (.background as a folder, or .background.tiff/.png of the
# picture and its @2x) and what macOS keeps of a mounted volume; nothing else, hidden or not (the first real image's top
# is listed by the Mac check of a release, DMG spec §11)
DMG_HIDDEN = (".background", ".background.tiff", ".background.png", ".DS_Store", ".VolumeIcon.icns", ".fseventsd",
              ".Trashes", ".Spotlight-V100", ".TemporaryItems", ".DocumentRevisions-V100", ".apdisk")


def dmg_layout(mount):
    """[problem] of a mounted image's top: one Hub.app (a folder, never a link out of the image), the link to
    /Applications, the hidden files of DMG_HIDDEN."""
    names = sorted(os.listdir(mount))
    stray = [n for n in names if n not in (NAME + ".app", "Applications") + DMG_HIDDEN]
    app = os.path.join(mount, NAME + ".app")
    if NAME + ".app" not in names or stray or os.path.islink(app) or not os.path.isdir(app):
        return [f"holds {names}, not one {NAME}.app folder"]
    link = os.path.join(mount, "Applications")
    if os.path.lexists(link) and (not os.path.islink(link) or os.readlink(link) != "/Applications"):
        return ["Applications is not the link to /Applications"]
    return []


def app_version(app):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return info.get("CFBundleShortVersionString") if isinstance(info, dict) else None


def sign_dmgs(folder, profile, team, identity_name=None, keep=False):
    """--dmg: every release .dmg of folder checked first (dmg_problems), then each signed (no runtime: a disk image),
    notarized, stapled and checked by Gatekeeper as a disk image; <folder>/signed/ gets them with signed.json."""
    dmgs = sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".dmg"))
    if not dmgs:
        raise BadKit(f"{folder}: no .dmg to sign")
    work = tempfile.mkdtemp(prefix="hub-desktop-dmg-sign-")
    try:
        bad = [b for d in dmgs for b in dmg_problems(d, team, work)]
        if bad:
            raise Refused("; ".join(bad))
        identity = find_identity(identity_name, team)
        out = os.path.join(folder, SIGNED)
        os.makedirs(out, exist_ok=True)
        done = {"v": 1, "team": team, "dmgs": []}
        for src in dmgs:
            name = os.path.basename(src)
            dmg = os.path.join(out, name)
            shutil.copy2(src, dmg)
            run(["codesign", "--force", "--sign", identity, "--timestamp", dmg], timeout=600)
            got = codesign_info(dmg)   # an --identity of another team would sign it so: never notarized then
            if got["signature"] != "developer-id" or got["team"] != team:
                shutil.rmtree(out, ignore_errors=True)   # no copy signed by another team is left to hand back
                raise Refused(f"{name}: signed {got['signature']} of team {got['team']}, not the Developer ID of {team}")
            sid = notarize(dmg, auth_of(profile), out, name)
            run(["xcrun", "stapler", "staple", dmg])
            done["dmgs"].append({"name": name, "size": os.path.getsize(dmg), "sha256": sha256(dmg), "notarized": sid,
                                 "from": sha256(src)})
            bad = dmg_gatekeeper(dmg)
            if bad:
                raise Refused(f"{name}: " + "; ".join(bad))
        with open(os.path.join(out, "signed.json"), "w") as f:
            json.dump(done, f, indent=1)
        return done
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def dmg_gatekeeper(dmg):
    """[problem] of a signed .dmg: Gatekeeper takes it as a notarized Developer ID disk image, the ticket is stapled."""
    spctl = shutil.which("spctl") or "/usr/sbin/spctl"
    bad = []
    code, out, err = run([spctl, "-a", "-t", "open", "--context", "context:primary-signature", "-vv", dmg], check=False)
    if code or "Notarized Developer ID" not in out + err:
        bad.append(f"Gatekeeper: {(out + err).strip()[-300:]}")
    code, out, err = run(["xcrun", "stapler", "validate", dmg], check=False)
    if code:
        bad.append(f"stapler validate: {(out + err).strip()[-300:]}")
    return bad


def notary_auth(a):
    """notarytool's sign-in from the arguments: a keychain profile, or an App Store Connect key (the pipeline's)."""
    if a.notary_profile:
        return a.notary_profile
    if not (a.notary_key and a.notary_key_id and a.notary_issuer):
        raise BadKit("notarization needs --notary-profile, or --notary-key with --notary-key-id and --notary-issuer")
    return ["--key", a.notary_key, "--key-id", a.notary_key_id, "--issuer", a.notary_issuer]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sign.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("kit", help="the kit's folder, or with --dmg a folder of release .dmg files")
    ap.add_argument("--team", help="the Team ID this signer signs for (required): a kit naming another is refused")
    ap.add_argument("--dmg", action="store_true", help="sign the release's .dmg files of the folder")
    ap.add_argument("--notary-profile", help="the profile `xcrun notarytool store-credentials` made")
    ap.add_argument("--notary-key", help="an App Store Connect API key (.p8) instead of a profile")
    ap.add_argument("--notary-key-id")
    ap.add_argument("--notary-issuer")
    ap.add_argument("--identity", help="the certificate's name (by default the one Developer ID Application of the "
                                       "Team ID)")
    ap.add_argument("--keep-work", action="store_true")
    a = ap.parse_args(argv)
    if sys.platform != "darwin":
        print("sign.py: only a Mac signs (codesign, notarytool, ditto)", file=sys.stderr)
        return 2
    try:
        if not re.fullmatch(r"[A-Z0-9]{10}", a.team or ""):
            raise BadKit("--team: the Team ID this signer signs for (10 letters and digits) — a kit naming another is "
                         "refused")
        auth = notary_auth(a)
        if a.dmg:
            done = sign_dmgs(os.path.abspath(a.kit), auth, a.team, a.identity, a.keep_work)
            print(f"signed: {len(done['dmgs'])} .dmg in {os.path.join(os.path.abspath(a.kit), SIGNED)}")
            return 0
        done = sign_kit(os.path.abspath(a.kit), auth, a.identity, a.keep_work, a.team)
    except BadKit as e:
        print(f"sign.py: {e}", file=sys.stderr)
        return 2
    except Refused as e:
        print(f"sign.py: REFUSED: {e}", file=sys.stderr)
        return 1
    print(f"signed: {os.path.join(os.path.abspath(a.kit), SIGNED)} ({len(done['apps'])} apps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
