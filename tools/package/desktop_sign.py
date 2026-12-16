"""The Developer ID signature of the desktop app (spec of the Mac app §10.1), in one file of the stdlib alone: the Mac
that holds the certificate runs it on a kit of unsigned apps and gives back the signed ones — nothing else of the
repository is needed there. tools/package/desktop.py imports the same functions for a build on a Mac that holds the
certificate itself, and checks what comes back (`desktop.py finish`).

  python3 sign.py <kit> --notary-profile <profile> [--identity "Developer ID Application: <name> (<TEAM>)"]

<kit> is the folder `desktop.py kit` made: kit.json, the unsigned apps as zips (ditto) and this file as sign.py. For
each app, on the first failure it stops and says why:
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
SEED = "seed"
NOTARY_WAIT = "2h"
# as tools/package/macapp.py (this file is copied alone to the Mac that signs)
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
    return isinstance(doc.get("apps"), list) and bool(doc["apps"]) and all(kit_app(x) for x in doc["apps"])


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


def sign_kit(kit, profile, identity_name=None, keep=False):
    """Sign, notarize, staple and check every app of the kit; signed.json's document."""
    doc = read_kit(kit)
    out = os.path.join(kit, SIGNED)
    os.makedirs(out, exist_ok=True)
    identity = find_identity(identity_name, doc["team"])
    work = tempfile.mkdtemp(prefix="hub-desktop-sign-")
    done = {"v": 1, "version": doc.get("version"), "team": doc["team"], "apps": []}
    try:
        for item in doc["apps"]:
            src = os.path.join(kit, item["file"])
            if not os.path.isfile(src) or os.path.getsize(src) != item["size"] or sha256(src) != item["sha256"]:
                raise Refused(f"{item['file']}: not the file kit.json names (size or sha256)")
            folder = os.path.join(work, item["name"])
            os.makedirs(folder)
            run(["ditto", "-x", "-k", src, folder])
            app = os.path.join(folder, NAME + ".app")
            if not os.path.isdir(app):
                raise Refused(f"{item['file']}: no {NAME}.app inside")
            print(f"{item['name']}: signing", flush=True)
            sign(app, "developer-id", work, doc["entitlements"], identity)
            bad = check_signature(app, "developer-id", doc["entitlements"], doc["reasons"], doc["team"])
            if bad:
                raise Refused(f"{item['name']}: " + "; ".join(bad))
            print(f"{item['name']}: notarizing (Apple answers in minutes, sometimes longer)", flush=True)
            sid = notarize(zip_app(app, os.path.join(work, item["name"] + ".notary.zip")),
                           ["--keychain-profile", profile], out, item["name"])
            run(["xcrun", "stapler", "staple", app])
            bad = check_gatekeeper(app)
            if bad:
                raise Refused(f"{item['name']}: " + "; ".join(bad))
            target = zip_app(app, os.path.join(out, item["name"] + ".signed.zip"))
            done["apps"].append({"name": item["name"], "file": os.path.basename(target),
                                 "size": os.path.getsize(target), "sha256": sha256(target), "notarized": sid})
            print(f"{item['name']}: signed, notarized and stapled", flush=True)
        with open(os.path.join(out, "signed.json"), "w") as f:
            json.dump(done, f, indent=1)
        return done
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sign.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("kit")
    ap.add_argument("--notary-profile", required=True, help="the profile `xcrun notarytool store-credentials` made")
    ap.add_argument("--identity", help="the certificate's name (by default the one Developer ID Application of the "
                                       "kit's Team ID)")
    ap.add_argument("--keep-work", action="store_true")
    a = ap.parse_args(argv)
    if sys.platform != "darwin":
        print("sign.py: only a Mac signs (codesign, notarytool, ditto)", file=sys.stderr)
        return 2
    try:
        done = sign_kit(os.path.abspath(a.kit), a.notary_profile, a.identity, a.keep_work)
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
