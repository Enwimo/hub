"""The desktop app's build (tools/package/desktop.py): Hub.app from desktop/, signed from the inside out, notarized with
the Developer ID, its zip and .dmg, the checks and the sheet.

What must hold: the Developer ID is refused before anything is built when its settings are missing, naming what is
missing; every program and library is signed before the bundle that holds it and the app last, each with exactly the
entitlements of build/fuses.mjs; the certificate lives in a keychain of the build alone that is gone after it, the
account's keychain list as it was, even when the build fails; a refused notarization stops the build with Apple's log
beside it; app.asar must match its integrity in Info.plist. On Linux the Mac's tools are stand-ins that remember what was
signed how; the real build runs on the Mac bridge. One test assembles the real app from Electron's zip when this machine
has it (desktop/node_modules and the zip in the build's cache)."""
import tests  # noqa: F401 - keeps the machine's settings out
import platforms
import contextlib
import importlib.util
import io
import json
import os
import plistlib
import shutil
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests import winsafe

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(REPO, "tools", "package")
THIN = b"\xcf\xfa\xed\xfe" + b"\0" * 60
TEAM = "ABCDE12345"
PAGES = "https://example.github.io/hub"
APP_ENTS = ["com.apple.security.cs.allow-jit", "com.apple.security.device.audio-input"]
JIT = ["com.apple.security.cs.allow-jit"]
PLAN = {"fuses": {"RunAsNode": False, "OnlyLoadAppFromAsar": True},
        "entitlements": {"app": APP_ENTS, "Helper (Renderer)": JIT, "Helper (GPU)": JIT},
        "reasons": {e: "why" for e in APP_ENTS}, "name": "Hub", "scheme": "icons8-hub", "min_macos": "13.5"}


def load():
    sys.path.insert(0, PKG)
    spec = importlib.util.spec_from_file_location("hub_package_desktop", os.path.join(PKG, "desktop.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def put(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def asar(files):
    """An asar as @electron/asar writes it: a pickle of the header's JSON, then the files' bytes."""
    text = json.dumps({"files": files}).encode()
    pad = b"\0" * (-len(text) % 4)
    inner = struct.pack("<Ii", len(text) + 4 + len(pad), len(text)) + text + pad
    return struct.pack("<II", 4, len(inner)) + inner


def fake_app(root, version="1.0.0"):
    """Hub.app laid out as @electron/packager makes it, Mach-O files as headers only."""
    m = load()
    app = os.path.join(root, "Hub.app")
    c = os.path.join(app, "Contents")
    put(os.path.join(c, "MacOS", "Hub"), THIN)
    data = asar({"package.json": {"size": 2, "offset": "0"},
                 "src": {"files": {"ui": {"files": {"logo.svg": {"size": 0, "offset": "2"}}}}}})
    put(os.path.join(c, "Resources", "app.asar"), data + b"{}")
    put(os.path.join(c, "Resources", "install", "install.sh"), b"#!/bin/bash\nHUB_INSTALL_SERVER='https://x'\n")
    for name in m.LICENSES:
        put(os.path.join(c, "Resources", name), b"Copyright (c) Electron contributors\n" * 10)
    put(os.path.join(c, "Resources", m.FFMPEG_NOTE), b"the free-codec libffmpeg of Electron\n")
    fw = os.path.join(c, "Frameworks", "Electron Framework.framework")
    put(os.path.join(fw, "Versions", "A", "Electron Framework"), THIN)
    put(os.path.join(fw, "Versions", "A", "Libraries", "libffmpeg.dylib"), THIN)
    put(os.path.join(fw, "Versions", "A", "Helpers", "chrome_crashpad_handler"), THIN)
    put(os.path.join(fw, "Versions", "A", "Resources", "Info.plist"), b"x")
    winsafe.try_symlink("A", os.path.join(fw, "Versions", "Current"))
    winsafe.try_symlink("Versions/Current/Electron Framework", os.path.join(fw, "Electron Framework"))
    sq = os.path.join(c, "Frameworks", "Squirrel.framework")
    put(os.path.join(sq, "Versions", "A", "Squirrel"), THIN)
    put(os.path.join(sq, "Versions", "A", "Resources", "ShipIt"), THIN)
    for helper in ("Hub Helper", "Hub Helper (Renderer)", "Hub Helper (GPU)", "Hub Helper (Plugin)"):
        put(os.path.join(c, "Frameworks", helper + ".app", "Contents", "MacOS", helper), THIN)
    info = {"CFBundleIdentifier": m.BUNDLE_ID, "CFBundleExecutable": "Hub", "CFBundleName": "Hub",
            "CFBundleShortVersionString": version, "LSMinimumSystemVersion": "13.5",
            "CFBundleURLTypes": [{"CFBundleURLName": "Hub", "CFBundleURLSchemes": ["icons8-hub"]}],
            "NSMicrophoneUsageDescription": "the microphone",
            "ElectronAsarIntegrity": {"Resources/app.asar": {"algorithm": "SHA256",
                                                             "hash": m.asar_header_hash(
                                                                 os.path.join(c, "Resources", "app.asar"))}}}
    with open(os.path.join(c, "Info.plist"), "wb") as f:
        plistlib.dump(info, f)
    return app


class Pieces(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.root = tempfile.mkdtemp(prefix="desktop-")
        self.addCleanup(platforms.current.rmtree, self.root)

    def rel(self, app, paths):
        return [os.path.relpath(p, os.path.dirname(app)).replace(os.sep, "/") for p in paths]   # Windows: \ in relpath

    def test_inside_out_every_program_before_its_bundle_and_the_app_last(self):
        app = fake_app(self.root)
        order = self.rel(app, self.m.sign_order(app))
        self.assertEqual(order[-1], "Hub.app")
        fw = "Hub.app/Contents/Frameworks/Electron Framework.framework"
        for inner in ("/Versions/A/Libraries/libffmpeg.dylib", "/Versions/A/Helpers/chrome_crashpad_handler"):
            self.assertLess(order.index(fw + inner), order.index(fw))
        self.assertLess(order.index("Hub.app/Contents/Frameworks/Squirrel.framework/Versions/A/Resources/ShipIt"),
                        order.index("Hub.app/Contents/Frameworks/Squirrel.framework"))
        # a bundle's own program is signed with its bundle; links never
        self.assertNotIn(fw + "/Versions/A/Electron Framework", order)
        self.assertNotIn("Hub.app/Contents/MacOS/Hub", order)
        self.assertFalse([p for p in order if "Current" in p or p.endswith("framework/Electron Framework")])
        self.assertEqual(len(order), len(set(order)))
        helpers = [p for p in order if p.endswith(".app") and "Helper" in p]
        self.assertEqual(len(helpers), 4)

    def test_entitlements_by_role_the_app_both_renderer_and_gpu_the_jit_others_none(self):
        app = fake_app(self.root)
        got = {os.path.basename(p): self.m.entitlements_of(p, PLAN["entitlements"]) for p in self.m.sign_order(app)
               if p.endswith(".app")}
        self.assertEqual(got, {"Hub Helper.app": [], "Hub Helper (Renderer).app": JIT, "Hub Helper (GPU).app": JIT,
                               "Hub Helper (Plugin).app": [], "Hub.app": APP_ENTS})

    def test_the_asar_must_match_its_integrity_and_be_the_only_code(self):
        app = fake_app(self.root)
        self.assertEqual(self.m.check_bundle(app, PLAN, "1.0.0"), [])
        self.assertEqual(len(self.m.check_bundle(app, PLAN, "1.0.1", check=True)), 2)    # the id and the version
        res = os.path.join(app, "Contents", "Resources")
        with open(os.path.join(res, "app.asar"), "wb") as f:      # another archive under the same Info.plist
            f.write(asar({"main.js": {"size": 2, "offset": "0"}}) + b"{}")
        put(os.path.join(res, "default_app.asar"), b"x")
        bad = self.m.check_bundle(app, PLAN, "1.0.0")
        self.assertTrue(any("ElectronAsarIntegrity" in b for b in bad), bad)
        self.assertTrue(any("default_app.asar" in b for b in bad), bad)

    def test_electrons_licenses_go_inside_the_app(self):
        app = fake_app(self.root)
        res = os.path.join(app, "Contents", "Resources")
        self.assertEqual(self.m.check_bundle(app, PLAN, "1.0.0"), [])
        # as @electron/packager leaves them: beside Hub.app, where neither the .dmg nor the update's zip takes them
        for name in self.m.LICENSES:
            os.replace(os.path.join(res, name), os.path.join(self.root, name))
        bad = self.m.check_bundle(app, PLAN, "1.0.0")
        self.assertEqual(sorted(b.split(":")[0] for b in bad),
                         ["no Contents/Resources/LICENSE.electron.txt", "no Contents/Resources/LICENSES.chromium.html"])
        put(os.path.join(res, "LICENSE.electron.txt"), b"")                    # an empty file is no license either
        self.assertEqual(len(self.m.check_bundle(app, PLAN, "1.0.0")), 2)

    def test_the_app_carries_its_install_script_and_the_screens_core_files(self):
        app = fake_app(self.root)
        res = os.path.join(app, "Contents", "Resources")
        self.assertEqual(self.m.check_carried(res, True), [])
        put(os.path.join(res, "install", "install.sh"), b"#!/bin/bash\nHUB_INSTALL_SERVER='@@HUB_DELIVER_URL@@'\n")
        self.assertEqual(self.m.check_carried(res, False), [])          # a stand's app: the marks may stay
        self.assertEqual(len(self.m.check_carried(res, True)), 1)       # a release's: a server written in
        os.unlink(os.path.join(res, "install", "install.sh"))
        self.assertIn("no installer", self.m.check_carried(res, False)[0])
        with open(os.path.join(res, "app.asar"), "wb") as f:
            f.write(asar({"package.json": {"size": 2, "offset": "0"}}) + b"{}")
        put(os.path.join(res, "install", "install.sh"), b"#!/bin/bash\n")
        self.assertEqual(self.m.check_carried(res, False), ["app.asar has no src/ui/logo.svg: the screens would show none"])

    def test_the_install_script_is_the_open_builds_never_a_delivery_servers(self):
        self.assertEqual((self.m.install_script()[1], b"@@HUB_DELIVER_URL@@" in self.m.install_script()[0]),
                         (False, True))                                  # a stand's: unbound
        opened, bound = self.m.install_script("https://example.github.io/hub")
        self.assertTrue(bound)
        self.assertIn(b"\nHUB_INSTALL_FLAVOR=open\n", opened)
        self.assertIn(b"https://example.github.io/hub", opened)
        res = os.path.join(fake_app(self.root), "Contents", "Resources")
        put(os.path.join(res, "install", "install.sh"), opened)
        self.assertEqual(self.m.check_carried(res, True), [])           # its key mark stays: the open build has none
        with self.assertRaises(TypeError):                               # no delivery server, no key: no way to pass one
            self.m.install_script("https://example.github.io/hub", "https://deliver.example.test", "k-1")

    def test_the_scheme_and_the_microphone_reason_are_checked(self):
        app = fake_app(self.root)
        p = os.path.join(app, "Contents", "Info.plist")
        with open(p, "rb") as f:
            info = plistlib.load(f)
        info["CFBundleURLTypes"][0]["CFBundleURLSchemes"].append("http")
        info["NSMicrophoneUsageDescription"] = " "
        with open(p, "wb") as f:
            plistlib.dump(info, f)
        self.assertEqual(len(self.m.check_bundle(app, PLAN, "1.0.0")), 2)

    def test_fuses_read_back_must_be_the_plan(self):
        self.assertEqual(self.m.check_fuses({"RunAsNode": False, "OnlyLoadAppFromAsar": True, "Other": True},
                                            PLAN["fuses"]), [])
        self.assertEqual(len(self.m.check_fuses({"RunAsNode": True}, PLAN["fuses"])), 2)

    def test_info_plist_strings_are_escaped_and_named_as_electrons_folders(self):
        self.assertEqual(self.m.strings_text({"K": 'a "b" \\ c\nd'}), '"K" = "a \\"b\\" \\\\ c\\nd";\n')
        self.assertEqual((self.m.lproj("pt-BR"), self.m.lproj("ru")), ("pt_BR.lproj", "ru.lproj"))

    def test_the_microphone_has_a_reason_in_english_and_russian(self):
        got = self.m.texts()
        self.assertTrue(got["en"][self.m.MIC].strip())
        self.assertTrue(got["ru"][self.m.MIC].strip())
        self.assertTrue(all(k.startswith("app.") for own in got.values() for k in own))

    def test_the_budget_names_both_platforms_and_stops_what_is_over_it(self):
        with open(self.m.BUDGET) as f:
            budget = json.load(f)
        for plat in ("mac-arm64", "mac-x64"):
            self.assertEqual(set(budget[plat]), {"app", "app_lean", "zip", "dmg", "dmg_lean"})
            self.assertLessEqual(budget[plat]["dmg"], 800 * 10 ** 6)   # the acceptance limit (spec §10.1)
            self.assertTrue(all(isinstance(v, int) and v > 10 ** 7 for v in budget[plat].values()))
        over = budget["mac-arm64"]["dmg"] + 1
        self.assertEqual(len(self.m.check_budget({"dmg": over, "zip": 1}, "arm64")), 1)
        self.assertEqual(self.m.check_budget({"dmg": 1}, "x64"), [])
        self.assertEqual(len(self.m.check_budget({"dmg": 1}, "arm64", os.path.join(self.root, "none.json"))), 1)

    def test_the_dmg_pictures_are_the_size_of_its_window(self):
        w, h = self.m.WINDOW
        for sign, kind in (("developer-id", "signed"), ("adhoc", "adhoc")):
            for name, size in ((f"desktop-{kind}.png", (w, h)), (f"desktop-{kind}@2x.png", (2 * w, 2 * h))):
                with open(os.path.join(PKG, "mac", name), "rb") as f:
                    self.assertEqual(struct.unpack(">II", f.read(24)[16:24]), size, name)
            self.assertTrue(self.m.background(sign).endswith(f"desktop-{kind}.png"))
        for x, y in self.m.ICONS.values():
            self.assertTrue(0 < x < w and 0 < y < h)

    def test_names_of_the_files_the_release_and_the_feed(self):
        self.assertEqual(self.m.base_name("1.2.3", "x64"), "Hub-1.2.3-mac-x64")
        self.assertEqual(self.m.base_name("1.2.3", "arm64", check=True), "Hub-1.2.3-check-mac-arm64")
        self.assertEqual(self.m.sheet_name("1.2.3"), "desktop-1.2.3.json")
        self.assertEqual(self.m.tag_of("1.2.3"), "desktop-v1.2.3")    # never v1.2.3: hubs of git take v* tags
        # the first release is 0.1.0 ("Hub.app 0.1.0 (alpha)"): a version of the alpha's 0.x.y is a version
        self.assertTrue(self.m.VERSION.fullmatch("0.1.0"))
        self.assertEqual(self.m.package_version(), "0.1.0")           # the build's default: desktop/package.json
        self.assertEqual(self.m.feed_of("0.1.0", "x64", "icons8/hub")["releases"][0]["updateTo"]["url"],
                         "https://github.com/icons8/hub/releases/download/desktop-v0.1.0/Hub-0.1.0-mac-x64.zip")
        self.assertEqual((self.m.bundle_of(), self.m.bundle_of(True)), ("com.icons8.hub.desktop", "com.icons8.hub.desktop.check"))
        feed = self.m.feed_of("1.2.3", "arm64", "example/hub")
        self.assertEqual(feed["currentRelease"], "1.2.3")
        self.assertEqual(feed["releases"][0]["updateTo"]["url"],
                         "https://github.com/example/hub/releases/download/desktop-v1.2.3/Hub-1.2.3-mac-arm64.zip")
        self.assertEqual(feed["releases"][0]["version"], "1.2.3")

    def test_the_update_source_beside_the_code_names_github_and_the_signature_only(self):
        path = self.m.update_into(self.root, "example/hub", "developer-id")
        with open(path) as f:
            self.assertEqual(json.load(f), {"repo": "example/hub", "sign": "developer-id"})
        with open(self.m.update_into(self.root, "example/hub", "adhoc", "http://127.0.0.1:8123")) as f:
            self.assertEqual(json.load(f), {"repo": "example/hub", "sign": "adhoc", "check": True,
                                            "api": "http://127.0.0.1:8123"})

    def test_only_a_mac_signs_elsewhere_only_assembling(self):
        with mock.patch.object(self.m.sys, "platform", "linux"):
            code, _, err = self.main("--out", os.path.join(self.root, "out"))
        self.assertEqual(code, 1)
        self.assertIn("--assemble-only", err)

    def test_wrong_input_and_what_is_gone(self):
        for gone in ("--flavor", "--deliver-url", "--deliver-key", "--report-dsn"):   # 06.12: one build, no server
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.m.main(["--out", self.root, gone, "x"])
        self.assertEqual(self.main("--out", self.root, "--repo", "not a repo")[0], 2)
        self.assertEqual(self.main("--out", self.root, "--update-api", "http://127.0.0.1:1")[0], 2)   # a check build's
        self.assertEqual(self.main("kit", "--out", self.root, "--team", "short")[0], 2)
        self.assertEqual(self.main("--out", self.root, "--version", "1.2")[0], 2)
        self.assertEqual(self.main("--out", self.root, "--version", "1.0.0-beta.1")[0], 2)   # CFBundleVersion: numbers
        self.assertEqual(self.main("--out", self.root, "--arch", "ppc")[0], 2)

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.m.main(list(args))
        return code, out.getvalue(), err.getvalue()


def factory_out(root, tag="v1.13.0", archs=("arm64", "x64"), extra=(), contract=True):
    """A factory's output folder as tools/package/factory.py leaves it: release.json, each platform's environment (a
    tar.gz with its code-seed — the hub's own claude wrapper and the app's contract among it — its programs and the
    texts of licenses) and its sheet. extra: more paths inside each environment (an ffmpeg of an older release);
    contract False: the code of a release older than the app's hello."""
    extra = tuple(extra) + (("code-seed/modules/web/apphello.py",) if contract else ())
    import hashlib
    import tarfile
    out = os.path.join(root, "factory")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "release.json"), "w") as f:
        json.dump({"tag": tag, "runtime": 2}, f)
    for arch in archs:
        plat = f"mac-{arch}"
        name = f"agents-hub-{tag}-open-{plat}.tar.gz"
        top = os.path.join(root, f"env-{plat}", f"agents-hub-{tag}-open-{plat}")
        for rel in ("code-seed/core/version.py", "code-seed/hosts/nested/claude", "code-seed/modules/setup/chrome.py",
                    "runtime/python/bin/python3", "runtime/node/lib/node_modules/npm/node_modules/@npmcli/git/x.js",
                    "runtime/mcp/node_modules/chrome-devtools-mcp/package.json", "licenses/ffmpeg/LICENSE.md", *extra):
            put(os.path.join(top, *rel.split("/")), b"x")
        with tarfile.open(os.path.join(out, name), "w:gz") as tar:
            tar.add(top, arcname=os.path.basename(top))
        with open(os.path.join(out, name), "rb") as f:
            data = f.read()
        with open(os.path.join(out, f"agents-hub-{tag}-open-{plat}.json"), "w") as f:
            json.dump({"platform": plat, "tag": tag, "runtime": 2,
                       "archive": {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}}, f)
    return out


class Seed(unittest.TestCase):
    """The first install's seed (Resources/seed): the release's environment checked by its sheet and seed.json naming
    it — nothing else: Claude Code, Chrome for Testing and ffmpeg are never in the app (the owner's decision: their
    licenses give no right to hand them out); the hub downloads each from its maker. Never signed by the build."""

    def setUp(self):
        self.m = load()
        self.root = tempfile.mkdtemp(prefix="desktop-seed-")
        self.addCleanup(platforms.current.rmtree, self.root)
        self.src = factory_out(self.root)

    def test_the_seed_holds_the_releases_environment_only_named_by_its_sum(self):
        folder, doc = self.m.make_seed(os.path.join(self.root, "work"), self.src, "v1.13.0", "arm64")
        self.assertEqual((doc["release"], doc["platform"], doc["environment"]["runtime"]), ("v1.13.0", "mac-arm64", 2))
        self.assertEqual(sorted(doc), ["environment", "flavor", "platform", "release", "v"])
        self.assertEqual(sorted(os.listdir(folder)), ["agents-hub-v1.13.0-open-mac-arm64.tar.gz", "environment.json",
                                                      "install.json", "seed.json"])
        with open(os.path.join(folder, "install.json")) as f:     # the install script's entry: flat, the environment's
            flat = json.load(f)
        self.assertEqual(flat, {"platform": "mac-arm64", "flavor": "open", "name": "agents-hub-v1.13.0-open-mac-arm64.tar.gz",
                                "size": doc["environment"]["size"], "sha256": doc["environment"]["sha256"],
                                "runtime": 2})
        res = os.path.dirname(folder)
        self.assertEqual(self.m.check_seed(res), [])
        for wrong in ({**flat, "sha256": "0" * 64}, []):   # another environment's entry, not an object at all
            with open(os.path.join(folder, "install.json"), "w") as f:
                json.dump(wrong, f)
            self.assertEqual(len(self.m.check_seed(res)), 1)
        with open(os.path.join(folder, "install.json"), "w") as f:
            json.dump(flat, f)
        with open(os.path.join(folder, "seed.json")) as f:
            whole = f.read()
        with open(os.path.join(folder, "seed.json"), "w") as f:   # a part that is no object: named, not a traceback
            json.dump({**doc, "environment": None}, f)
        self.assertTrue(self.m.check_seed(res))
        with open(os.path.join(folder, "seed.json"), "w") as f:
            f.write(whole)
        with open(os.path.join(folder, "agents-hub-v1.13.0-open-mac-arm64.tar.gz"), "ab") as f:   # changed after the build
            f.write(b"x")
        self.assertEqual(len(self.m.check_seed(res)), 1)

    def test_claude_code_chrome_or_ffmpeg_in_the_seed_is_refused(self):
        """The seed a build of an earlier day made (Claude Code with its manifest, Chrome's zip) and an environment of
        a release that still carried ffmpeg: each named — red on the code that put them there."""
        folder, doc = self.m.make_seed(os.path.join(self.root, "work"), self.src, "v1.13.0", "arm64")
        res = os.path.dirname(folder)
        put(os.path.join(folder, "claude", "claude"), THIN)
        put(os.path.join(folder, "claude", "manifest.json"), b"{}")
        put(os.path.join(folder, "chrome-mac-arm64.zip"), b"zip")
        with open(os.path.join(folder, "seed.json"), "w") as f:
            json.dump({**doc, "claude": {"path": "claude/claude"}, "chrome": {"name": "chrome-mac-arm64.zip"}}, f)
        bad = self.m.check_seed(res)
        self.assertEqual(len(bad), 3, bad)
        self.assertIn("names ['claude', 'chrome']", bad[0])
        self.assertTrue(bad[1].startswith("Resources/seed/chrome-mac-arm64.zip: not the seed's") and "Chrome" in bad[1])
        self.assertTrue(bad[2].startswith("Resources/seed/claude: not the seed's") and "Claude Code" in bad[2])
        # anything else beside the environment is not the seed's either
        platforms.current.rmtree(os.path.join(folder, "claude"))
        os.unlink(os.path.join(folder, "chrome-mac-arm64.zip"))
        with open(os.path.join(folder, "seed.json"), "w") as f:
            json.dump(doc, f)
        put(os.path.join(folder, "notes.txt"), b"x")
        self.assertEqual(self.m.check_seed(res), ["Resources/seed/notes.txt: not the seed's — it holds the environment only"])
        # an environment with ffmpeg in it: refused when the seed is made, and named by the check of a made one
        older = factory_out(os.path.join(self.root, "older"), extra=("runtime/ffmpeg/bin/ffmpeg", "runtime/ffmpeg/bin/ffprobe"))
        with self.assertRaises(self.m.Refused) as e:
            self.m.make_seed(os.path.join(self.root, "work2"), older, "v1.13.0", "arm64")
        self.assertIn("runtime/ffmpeg: ffmpeg", str(e.exception))
        self.assertNotIn("bin/ffmpeg", str(e.exception))      # one line for the folder, not one for each of its files
        # git too (the owner: the hub takes the system's or downloads it) — an environment of today carries it
        with_git = factory_out(os.path.join(self.root, "git"), extra=("runtime/git/bin/git",))
        with self.assertRaises(self.m.Refused) as e:
            self.m.make_seed(os.path.join(self.root, "work3"), with_git, "v1.13.0", "arm64")
        self.assertIn("runtime/git: git", str(e.exception))

    def test_a_seed_older_than_the_apps_contract_is_refused(self):
        """The environment of a release whose code has no hello of the app (modules/web/apphello.py) would install a
        hub the app's window never opens: refused when the seed is made, and named by the check of a made one."""
        seed = sys.modules["desktop_seed"]   # the module that owns it (desktop.py loaded it)
        old = factory_out(os.path.join(self.root, "old"), contract=False)
        with self.assertRaises(self.m.Refused) as e:
            seed.make_seed(os.path.join(self.root, "work-old"), old, "v1.13.0", "arm64")
        self.assertIn(seed.CONTRACT, str(e.exception))
        folder, doc = seed.make_seed(os.path.join(self.root, "work"), self.src, "v1.13.0", "arm64")
        self.assertEqual(seed.check_seed(os.path.dirname(folder)), [])
        env = os.path.join(folder, doc["environment"]["name"])
        shutil.copy2(os.path.join(old, doc["environment"]["name"]), env)   # an older release's archive put in its place
        with open(os.path.join(folder, "seed.json"), "w") as f:
            json.dump({**doc, "environment": {**doc["environment"], "size": os.path.getsize(env),
                                              "sha256": seed.fetch.sha256(env)}}, f)
        bad = seed.check_seed(os.path.dirname(folder))
        self.assertTrue(any(seed.CONTRACT in b for b in bad), bad)
        # a file of that name deeper in the environment is not the hub's code
        deep = factory_out(os.path.join(self.root, "deep"), contract=False,
                           extra=("runtime/x/code-seed/modules/web/apphello.py",))
        with self.assertRaises(self.m.Refused):
            seed.make_seed(os.path.join(self.root, "work-deep"), deep, "v1.13.0", "arm64")

    def test_what_the_app_never_carries_by_name(self):
        flagged = lambda *names: [b.split(":")[0] for b in self.m.not_ours(names)]   # noqa: E731
        self.assertEqual(flagged("e/runtime/ffmpeg/bin/ffmpeg", "e/runtime/ffmpeg", "e/runtime/ffmpeg/bin"),
                         ["e/runtime/ffmpeg"])
        self.assertEqual(flagged("e\\runtime\\ffmpeg\\bin\\ffmpeg.exe"), ["e/runtime/ffmpeg"])
        self.assertEqual(flagged("e/runtime/chrome/155/chrome-mac-arm64/Google Chrome for Testing.app/x"),
                         ["e/runtime/chrome"])
        self.assertEqual(flagged("seed/chrome-mac-x64.zip", "seed/claude/claude", "x/lib/libavcodec.62.dylib",
                                 "x/node_modules/@anthropic-ai/claude-code/cli.js"),
                         ["seed/chrome-mac-x64.zip", "seed/claude", "x/lib/libavcodec.62.dylib",
                          "x/node_modules/@anthropic-ai"])
        # the hub's own code and programs, and the texts of licenses, are not these programs
        self.assertEqual(flagged("e/code-seed/hosts/nested/claude", "e/code-seed/modules/setup/chrome.py",
                                 "e/runtime/mcp/node_modules/chrome-devtools-mcp/build/index.js",
                                 "e/licenses/ffmpeg/LICENSE.md", "e/code-seed/core/ownclaude.py", "./",
                                 "e/runtime/node/lib/node_modules/npm/node_modules/@npmcli/git/lib/index.js",
                                 "e/licenses/git/COPYING"), [])
        self.assertEqual(flagged("e/runtime/git/libexec/git-core/git", "w/runtime/git/cmd/git.exe", "x/bin/git-lfs"),
                         ["e/runtime/git", "w/runtime/git", "x/bin/git-lfs"])
        # only the environment's top licenses/ holds texts: a program inside it, or a licenses folder deeper, is named
        self.assertEqual(flagged("e/licenses/ffmpeg/bin/ffmpeg", "e/runtime/x/licenses/ffmpeg/COPYING",
                                 "e/x/hosts/nested/claude", "e/licenses/claude"),
                         ["e/licenses/claude", "e/licenses/ffmpeg/bin/ffmpeg", "e/runtime/x/licenses/ffmpeg",
                          "e/x/hosts/nested/claude"])
        self.assertEqual(flagged("e/licenses/claude/", "e/licenses/git/"), [])   # folders of texts (a tar's folders)

    def test_an_environment_not_the_one_its_sheet_names_is_refused(self):
        with open(os.path.join(self.src, "agents-hub-v1.13.0-open-mac-x64.tar.gz"), "ab") as f:
            f.write(b"x")
        with self.assertRaises(self.m.Refused):
            self.m.seed_env(self.src, "v1.13.0", "x64")
        with self.assertRaises(self.m.Refused):
            self.m.seed_env(self.src, "v1.14.0", "arm64")                 # another release's folder
        self.assertEqual(self.m.seed_tag(self.src), "v1.13.0")

    def test_the_build_never_signs_the_seed(self):
        app = fake_app(self.root)
        put(os.path.join(app, "Contents", "Resources", "seed", "x", "program"), THIN)
        order = [os.path.relpath(p, app) for p in self.m.sign_order(app)]
        self.assertFalse([p for p in order if "seed" in p], order)



class Settings(unittest.TestCase):
    """The Developer ID's settings: missing ones are refused before anything is built, naming what is missing."""

    def setUp(self):
        self.m = load()
        self.root = tempfile.mkdtemp(prefix="desktop-sign-")
        self.addCleanup(platforms.current.rmtree, self.root)
        self.path = os.path.join(self.root, "sign-mac.json")
        self.p12 = put(os.path.join(self.root, "id.p12"), b"p12")
        self.pw = put(os.path.join(self.root, "id.pw"), b"secret\n")
        self.p8 = put(os.path.join(self.root, "AuthKey_X.p8"), b"p8")
        os.chmod(self.pw, 0o600)
        os.chmod(self.p8, 0o600)

    def write(self, **over):
        s = {"identity": f"Developer ID Application: Test ({TEAM})", "team": TEAM, "p12": self.p12,
             "p12_password_file": self.pw, "notary": {"key": self.p8, "key_id": "X", "issuer": "uuid"}}
        s.update(over)
        with open(self.path, "w") as f:
            json.dump({k: v for k, v in s.items() if v is not None}, f)

    def refused(self, **kw):
        with self.assertRaises(self.m.Stop) as e:
            self.m.settings(self.path, **kw)
        return str(e.exception)

    def test_no_settings_says_what_the_developer_id_needs(self):
        text = self.refused()
        self.assertIn(".p12", text)
        self.assertIn("App Store Connect", text)
        self.assertIn("--sign adhoc", text)

    def test_complete_settings_pass(self):
        self.write()
        self.assertEqual(self.m.settings(self.path)["team"], TEAM)

    def test_what_is_missing_is_named(self):
        self.write(notary={"key": self.p8, "key_id": "", "issuer": "u"}, team="short")
        text = self.refused()
        self.assertIn("notary.key_id", text)
        self.assertIn("team", text)
        self.write(notary=None)
        self.assertIn("notary.issuer", self.refused())
        self.assertEqual(self.m.settings(self.path, notarize=False)["team"], TEAM)   # a trial of the signature alone
        self.write(p12_password_file=None)
        self.assertIn("p12 and p12_password_file together", self.refused())

    @unittest.skipIf(os.name == "nt", "POSIX modes: Windows has no 0644 to refuse (the app is signed on a Mac)")
    def test_secrets_readable_by_others_are_refused(self):
        self.write()
        os.chmod(self.pw, 0o644)
        self.assertIn("chmod 600", self.refused())
        os.chmod(self.pw, 0o600)
        os.chmod(self.p8, 0o640)
        self.assertIn("chmod 600", self.refused())

    def test_assembling_only_never_opens_the_signing_settings(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(self.m, "stage", side_effect=self.m.Refused("staged")):
            code = self.m.main(["--out", os.path.join(self.root, "out"), "--assemble-only", "--sign", "developer-id",
                                "--signing", self.path])     # no settings there: not asked for
        self.assertEqual(code, 1)
        self.assertIn("staged", err.getvalue())

    def test_a_network_failure_fetching_electron_is_a_refusal_with_its_reason(self):
        import urllib.error
        staged = os.path.join(self.root, "stage")
        put(os.path.join(staged, "package.json"), json.dumps({"devDependencies": {"electron": "45.6.0"}}).encode())
        put(os.path.join(staged, "node_modules", "electron", "package.json"), b'{"version": "45.6.0"}')
        put(os.path.join(staged, "node_modules", "electron", "checksums.json"),
            json.dumps({"electron-v45.6.0-darwin-arm64.zip": "0" * 64}).encode())

        def down(url, timeout):
            raise urllib.error.URLError("no route to host")
        with self.assertRaises(self.m.Refused) as e:
            self.m.electron_zip(staged, "arm64", os.path.join(self.root, "cache"), opener=down)
        self.assertIn("no route to host", str(e.exception))

    def test_the_apps_libffmpeg_is_electrons_free_codec_build_checked_by_its_sum(self):
        """DMG spec §3, S3: the libffmpeg inside Electron Framework (built with H.264 and AAC) is replaced by the one
        Electron's release builds without patented codecs — its zip checked by the locked package's sum — and its note
        (origin, LGPL-2.1, source, how to replace it) goes beside the licenses."""
        import hashlib
        import zipfile
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("libffmpeg.dylib", THIN + b"free codecs")
        data = z.getvalue()
        staged = os.path.join(self.root, "stage")
        put(os.path.join(staged, "package.json"), json.dumps({"devDependencies": {"electron": "45.7.0"}}).encode())
        put(os.path.join(staged, "node_modules", "electron", "package.json"), b'{"version": "45.7.0"}')
        sums = {"ffmpeg-v45.7.0-darwin-arm64.zip": hashlib.sha256(data).hexdigest()}
        put(os.path.join(staged, "node_modules", "electron", "checksums.json"), json.dumps(sums).encode())
        asked = []

        def opener(url, timeout):
            asked.append(url)
            return contextlib.closing(io.BytesIO(data))
        app = fake_app(self.root)
        with mock.patch("urllib.request.urlopen", opener):
            got = self.m.swap_ffmpeg(app, staged, "arm64", os.path.join(self.root, "cache"), "156.0.1")
        self.assertEqual(asked, ["https://github.com/electron/electron/releases/download/v45.7.0/"
                                 "ffmpeg-v45.7.0-darwin-arm64.zip"])
        with open(os.path.join(app, self.m.FFMPEG), "rb") as f:
            self.assertEqual(f.read(), THIN + b"free codecs")
        self.assertEqual(got["zip"], "ffmpeg-v45.7.0-darwin-arm64.zip")
        with open(os.path.join(app, "Contents", "Resources", self.m.FFMPEG_NOTE), encoding="utf-8") as f:
            note = f.read()
        for words in ("Lesser General Public License version 2.1", "Chromium 156.0.1", "codesign --force --deep --sign -"):
            self.assertIn(words, note)
        sums["ffmpeg-v45.7.0-darwin-arm64.zip"] = "0" * 64   # another file than the release's: refused
        put(os.path.join(staged, "node_modules", "electron", "checksums.json"), json.dumps(sums).encode())
        platforms.current.rmtree(os.path.join(self.root, "cache"))
        with mock.patch("urllib.request.urlopen", opener), self.assertRaises(self.m.Refused):
            self.m.swap_ffmpeg(app, staged, "arm64", os.path.join(self.root, "cache"))
        os.unlink(os.path.join(app, "Contents", "Resources", self.m.FFMPEG_NOTE))
        self.assertTrue([b for b in self.m.check_bundle(app, {"min_macos": "13.5", "scheme": "icons8-hub"}, "1.0.0")
                         if self.m.FFMPEG_NOTE in b])

    def test_the_cli_refuses_with_code_2_and_builds_nothing(self):
        out = os.path.join(self.root, "out")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(self.m.sys, "platform", "darwin"), \
                mock.patch.object(self.m, "stage", side_effect=AssertionError("built")):
            code = self.m.main(["--out", out, "--sign", "developer-id", "--signing", self.path])
        self.assertEqual(code, 2)
        self.assertIn("no signing settings", err.getvalue())
        self.assertFalse(os.path.exists(out))


FAKE = r'''
import json, os, plistlib, sys, shutil, zipfile
state_path = os.environ["FAKE_MAC_STATE"]
try:
    state = json.load(open(state_path))
except (OSError, ValueError):
    state = {"signed": {}, "calls": [], "lists": json.loads(os.environ.get("FAKE_LIST",
                                                                           '["/Users/x/Library/Keychains/login.keychain-db"]'))}
HASH = "AB" * 20
NAME = "Developer ID Application: Test (ABCDE12345)"
tool, args = os.path.basename(sys.argv[0]), sys.argv[1:]
state["calls"].append([tool] + args)
out, err, code = "", "", 0


def sig_file(p):   # the signature travels with what is signed (a zip and its unpacking keep it): in _CodeSignature,
    # where a real one lives (a program's own is written into it: here a file of _CodeSignature beside it)
    if os.path.isdir(p):
        return os.path.join(p, "Contents" if os.path.isdir(os.path.join(p, "Contents")) else "", "_CodeSignature",
                            "fake.json")
    return os.path.join(os.path.dirname(p), "_CodeSignature", os.path.basename(p) + ".json")


def sig_of(p):
    s = state["signed"].get(os.path.realpath(p))
    if s is None and os.path.exists(sig_file(p)):
        s = json.load(open(sig_file(p)))
    return s


if tool == "codesign":
    if "--verify" in args:
        code = int(os.environ.get("FAKE_VERIFY", "0"))
    elif args[:1] == ["-dv"]:
        s = sig_of(args[-1])
        if s and s["kind"] == "-":
            err = "Signature=adhoc\nTeamIdentifier=not set\nflags=0x2(adhoc)\n"
        elif s:
            err = ("Authority=Developer ID Application: Test (%s)\nTeamIdentifier=%s\n" % (s["team"], s["team"]) +
                   ("Timestamp=Dec 3, 2026\n" if s["ts"] else "") +
                   ("flags=0x10000(runtime)\n" if s["rt"] else "flags=0x0(none)\n"))
        else:
            err, code = "code object is not signed at all\n", 1
    elif args[:3] == ["-d", "--entitlements", "-"]:
        s = sig_of(args[-1]) or {}
        ents = s.get("ents", []) + json.loads(os.environ.get("FAKE_STRAY", "[]"))
        if ents:
            out = plistlib.dumps({e: True for e in ents}).decode()
    elif "--sign" in args:
        ident = args[args.index("--sign") + 1]
        ents = []
        if "--entitlements" in args:
            ents = sorted(plistlib.load(open(args[args.index("--entitlements") + 1], "rb")))
        team = "ABCDE12345" if ident == HASH else None
        state["signed"][os.path.realpath(args[-1])] = {"kind": ident, "rt": "runtime" in args, "ts": "--timestamp" in args,
                                                       "ents": ents, "team": team}
        os.makedirs(os.path.dirname(sig_file(args[-1])), exist_ok=True)
        json.dump(state["signed"][os.path.realpath(args[-1])], open(sig_file(args[-1]), "w"))
elif tool == "security":
    if args[:1] == ["list-keychains"]:
        if "-s" in args:
            state["lists"] = args[args.index("-s") + 1:]
        else:
            out = "".join('    "%s"\n' % k for k in state["lists"])
    elif args[:1] == ["find-identity"]:
        how = os.environ.get("FAKE_IDENTITY", "valid")      # valid | untrusted | twice
        rows = {"valid": ['  1) %s "%s"' % (HASH, NAME)], "twice": ['  1) %s "%s"' % (HASH, NAME),
                                                                    '  2) %s "%s"' % ("CD" * 20, NAME)]}.get(how, [])
        if "-v" not in args and how == "untrusted":
            rows = ['  1) %s "%s" (CSSMERR_TP_NOT_TRUSTED)' % (HASH, NAME)]
        out = "\n".join(rows) + "\n     %d valid identities found\n" % len(rows)
    elif args[:1] == ["create-keychain"]:
        open(args[-1], "w").write("kc")
        state["lists"].append(args[-1])           # as the real one does: the new keychain joins the search list
    elif args[:1] == ["delete-keychain"]:
        os.unlink(args[-1])
        state["lists"] = [k for k in state["lists"] if k != args[-1]]     # and leaves the search list
elif tool == "xcrun":
    if args[:2] == ["notarytool", "submit"] and os.environ.get("FAKE_NOTARY") == "auth":
        err, code = "Error: HTTP status code: 401. Unable to authenticate.\n", 1
    elif args[:2] == ["notarytool", "submit"]:
        n = len([c for c in state["calls"] if c[:3] == ["xcrun", "notarytool", "submit"]])
        out = json.dumps({"id": "sub-%d" % n, "status": os.environ.get("FAKE_NOTARY", "Accepted")})
    elif args[:2] == ["notarytool", "log"]:
        out = json.dumps({"status": "Invalid", "issues": [{"message": "The binary is not signed."}]})
elif tool == "openssl":
    state.setdefault("stdin", []).append(sys.stdin.read() if "stdin" in args else None)
    open(args[args.index("-out") + 1], "w").write("pem" if "-nodes" in args else "p12")
    state.setdefault("modes", []).append(oct(os.stat(args[args.index("-out") + 1]).st_mode & 0o777))
elif tool == "spctl":
    err = "%s: accepted\nsource=Notarized Developer ID\n" % args[-1]
elif tool == "ditto":
    import tarfile
    if args[:2] == ["-c", "-k"]:      # the folder itself (a tar in the zip's place: links kept, as ditto keeps them)
        with tarfile.open(args[-1], "w") as t:
            t.add(args[-2], arcname=os.path.basename(args[-2]))
    elif args[:2] == ["-x", "-k"]:
        with tarfile.open(args[-2]) as t:
            t.extractall(args[-1], filter="tar")
    else:
        shutil.copytree(args[-2], args[-1], symlinks=True)
elif tool == "hdiutil":
    if args[:1] == ["attach"]:   # the image holds FAKE_DMG_APP (a signed app) as Hub.app, else an empty Hub.app
        mp = args[args.index("-mountpoint") + 1]
        if os.environ.get("FAKE_DMG_APP"):
            shutil.copytree(os.environ["FAKE_DMG_APP"], os.path.join(mp, "Hub.app"), symlinks=True)
        else:
            os.makedirs(os.path.join(mp, "Hub.app"), exist_ok=True)
        if os.environ.get("FAKE_DMG_EXTRA"):
            open(os.path.join(mp, os.environ["FAKE_DMG_EXTRA"]), "w").write("x")
json.dump(state, open(state_path, "w"))
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(code)
'''


@unittest.skipIf(os.name == "nt", "sh stand-ins")
class DeveloperID(unittest.TestCase):
    """The whole Developer ID path on stand-ins of codesign, security, xcrun, spctl, ditto and hdiutil."""

    def setUp(self):
        self.m = load()
        self.root = tempfile.mkdtemp(prefix="desktop-devid-")
        self.addCleanup(platforms.current.rmtree, self.root)
        bin_ = os.path.join(self.root, "bin")
        os.makedirs(bin_)
        fake = put(os.path.join(self.root, "fake.py"), FAKE.encode())
        for tool in ("codesign", "security", "xcrun", "spctl", "ditto", "hdiutil", "openssl"):
            p = os.path.join(bin_, tool)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\nexec "{sys.executable}" -c \'import sys; sys.argv[0] = "{tool}"; '
                        f'exec(open("{fake}").read())\' "$@"\n')
            os.chmod(p, 0o755)
        self.state = os.path.join(self.root, "state.json")
        env = mock.patch.dict(os.environ, {"PATH": bin_ + ":" + os.environ["PATH"], "FAKE_MAC_STATE": self.state})
        env.start()
        self.addCleanup(env.stop)
        p12, pw, p8 = (put(os.path.join(self.root, n), data) for n, data in (
            ("id.p12", b"x"), ("id.pw", b" the-p12-password\r\n"), ("key.p8", b"x")))   # written on Windows
        os.chmod(pw, 0o600)
        os.chmod(p8, 0o600)
        self.signing = os.path.join(self.root, "sign.json")
        with open(self.signing, "w") as f:
            json.dump({"identity": f"Developer ID Application: Test ({TEAM})", "team": TEAM, "p12": p12,
                       "p12_password_file": pw, "notary": {"key": p8, "key_id": "K", "issuer": "I"}}, f)
        self.out = os.path.join(self.root, "out")
        work = os.path.join(self.root, "work")
        os.makedirs(work)
        apps = os.path.join(self.root, "apps")

        def assemble(staged, out, arch, version, mode, zip_dir, icon=None, script=None, check=False,
                     sign="developer-id"):
            self.scripts.append(script)
            self.signs.append(("assemble", sign))
            app_ = fake_app(os.path.join(apps, arch), version)
            if check:   # a check build is its own app: its identifier says so
                path = os.path.join(app_, "Contents", "Info.plist")
                with open(path, "rb") as f:
                    info = plistlib.load(f)
                info["CFBundleIdentifier"] = self.m.bundle_of(True)
                with open(path, "wb") as f:
                    plistlib.dump(info, f)
            return app_
        self.scripts = []
        self.signs = []   # (what, the signature it was told): the fuses of the plan and of the app follow it

        def plan(staged, mode, sign="developer-id"):
            self.signs.append(("plan", sign))
            return PLAN
        self.seed_src = factory_out(self.root)

        def make_dmg(app, target, cache, sign):
            return put(target, b"dmg of " + app.encode())

        for name, value in (("stage", lambda w, v, npm=True, mode="release", only=None: os.path.join(w, "stage")),
                            ("plan", plan), ("electron_of", lambda s: ("45.6.0", {})),
                            ("electron_zip", lambda s, a, c: c), ("assemble", assemble),
                            ("fuses_of", lambda s, a: dict(PLAN["fuses"])), ("make_dmg", make_dmg),
                            ("chromium_of", lambda s, v: {"chromium": "156", "node": "24"}),
                            ("commit", lambda: "c" * 40), ("dirty", lambda: []),
                            ("free_ffmpeg", lambda s, a, c: (put(os.path.join(self.root, f"free-{a}.dylib"), THIN + b"free"),
                                                             f"ffmpeg-v45.6.0-darwin-{a}.zip"))):
            p = mock.patch.object(self.m, name, value)
            p.start()
            self.addCleanup(p.stop)
        real = tempfile.mkdtemp

        def mkdtemp(prefix="", dir=None):   # the build's work folder is known to the test; the .dmg's mount and copy are not
            return work if prefix.startswith("hub-desktop-build") else real(prefix=prefix, dir=dir or self.root)
        for p in (mock.patch.object(self.m.sys, "platform", "darwin"),
                  mock.patch.object(self.m, "OPENSSL", "openssl"),          # the stand-in on the PATH
                  mock.patch.object(self.m.tempfile, "mkdtemp", mkdtemp),
                  mock.patch.object(self.m.desktop_dmg, "make_icon", lambda out: put(out, b"icns"))):
            p.start()
            self.addCleanup(p.stop)

    def run_build(self, *extra):
        # a Developer ID build is the self-contained one: the release's seed
        if "--seed-from" not in extra:
            extra = ("--seed-from", self.seed_src, *extra)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.m.main(["--out", self.out, "--sign", "developer-id", "--signing", self.signing,
                                "--version", "1.0.0", "--keep-work", "--pages", PAGES, *extra])
        with open(self.state) as f:
            return code, out.getvalue() + err.getvalue(), json.load(f)

    def test_signed_notarized_stapled_and_listed(self):
        code, text, st = self.run_build()
        self.assertEqual(code, 0, text)
        calls = st["calls"]
        with open(os.path.join(self.out, "desktop-1.0.0.json")) as f:
            sheet = json.load(f)
        self.assertEqual((sheet["sign"], sheet["team"], sheet["electron"]), ("developer-id", TEAM, "45.6.0"))
        self.assertEqual({s for _, s in self.signs}, {"developer-id"})
        for plat in ("mac-arm64", "mac-x64"):
            part = sheet["builds"][plat]
            self.assertEqual(set(part["notarized"]), {"app", "app-lean", "app-seeded", "dmg"})
            self.assertEqual(part["zip"]["name"], f"Hub-1.0.0-{plat}.zip")
            self.assertEqual(part["dmg"]["name"], f"Hub-1.0.0-{plat}.dmg")
            for ext in ("zip", "dmg"):
                self.assertEqual(os.path.getsize(os.path.join(self.out, part[ext]["name"])), part[ext]["size"])
            for copy in ("lean", "seeded"):
                app_signed = [s for s in part["signed"][copy] if s["path"] == "Hub.app"]
                self.assertEqual(app_signed, [{"path": "Hub.app", "entitlements": APP_ENTS}])
                self.assertEqual(part["signed"][copy][-1]["path"], "Hub.app")
        # every signature: the identity, the hardened runtime, a secure timestamp, the build's own keychain
        signs = [c for c in calls if c[0] == "codesign" and "--sign" in c]
        self.assertTrue(signs)
        kc = os.path.join(self.root, "work", "signing.keychain-db")
        for c in signs:
            self.assertEqual(c[c.index("--sign") + 1], "AB" * 20)      # the identity by its hash, never by its name
            self.assertIn("--timestamp", c)
            self.assertEqual(c[c.index("--keychain") + 1], kc)
            if not c[-1].endswith(".dmg"):
                self.assertEqual(c[c.index("--options") + 1], "runtime")
        # the keychain was made for the build, listed only while it signed, and is gone; the list is as it was
        self.assertFalse(os.path.exists(kc))
        self.assertEqual(st["lists"], ["/Users/x/Library/Keychains/login.keychain-db"])
        self.assertIn(["security", "delete-keychain", kc], calls)
        # the .p12's password is read by openssl from its file, never on a command line; nothing of it is left
        self.assertFalse([c for c in calls if any("the-p12-password" in x for x in c)])
        # locks itself after an hour, never on sleep (a notarization waits for hours)
        self.assertIn(["security", "set-keychain-settings", "-u", "-t", "3600", kc], calls)
        self.assertEqual(st["stdin"][0], "the-p12-password\n")      # read on stdin, the file's spaces and CR dropped
        self.assertEqual(set(st["modes"]), {"0o600"})                # the unwrapped key is never readable by others
        self.assertFalse([n for n in os.listdir(os.path.join(self.root, "work")) if n.startswith("identity.")])
        # the app is stapled before the update's zip is made of it; the .dmg is signed, notarized and stapled
        order = [" ".join(c[:3]) for c in calls]
        arm = [i for i, c in enumerate(calls) if c[0] == "ditto" and c[-1].endswith("Hub-1.0.0-mac-arm64.zip")][0]
        staple = [i for i, c in enumerate(calls) if c[:3] == ["xcrun", "stapler", "staple"] and
                  c[-1].endswith(os.path.join("arm64", "Hub.app"))][0]
        self.assertLess(staple, arm)
        dmg = os.path.join(self.out, "Hub-1.0.0-mac-arm64.dmg")
        self.assertIn(["xcrun", "stapler", "staple", dmg], calls)
        self.assertTrue(any(c[:3] == ["xcrun", "notarytool", "submit"] and c[3] == dmg for c in calls))
        self.assertTrue(any(c[0] == "spctl" for c in calls))
        self.assertGreater(order.count("xcrun notarytool submit"), 3)

    def test_the_apps_install_script_is_the_open_builds_and_its_update_reads_github(self):
        code, text, _ = self.run_build("--arch", "arm64", "--no-notarize")
        self.assertEqual(code, 0, text)
        script = self.scripts[-1]
        self.assertIn(b"HUB_INSTALL_SERVER='" + PAGES.encode() + b"'", script)
        self.assertIn(b"\nHUB_INSTALL_FLAVOR=open\n", script)
        self.assertNotIn(b"@@HUB_DELIVER_URL@@", script)
        with open(os.path.join(self.out, "desktop-1.0.0.json")) as f:
            sheet = json.load(f)
        self.assertEqual((sheet["install"], sheet["repo"]), ({"bound": True, "pages": PAGES}, "icons8/hub"))
        self.assertNotIn("flavor", sheet)
        # where the app reads its own releases: beside its code, with how it is signed (Squirrel needs a Developer ID);
        # no delivery server, no key, no crash reports (06.12)
        stage = os.path.join(self.root, "work", "stage")
        with open(os.path.join(stage, "update.json")) as f:
            self.assertEqual(json.load(f), {"repo": "icons8/hub", "sign": "developer-id"})
        for gone in ("deliver.json", "report.json"):
            self.assertFalse(os.path.exists(os.path.join(stage, gone)))
        # the update's feed names the zip on the GitHub release of desktop-v1.0.0
        with open(os.path.join(self.out, "Hub-1.0.0-mac-arm64.feed.json")) as f:
            feed = json.load(f)
        self.assertEqual(feed["releases"][0]["updateTo"]["url"],
                         "https://github.com/icons8/hub/releases/download/desktop-v1.0.0/Hub-1.0.0-mac-arm64.zip")
        self.assertEqual(sheet["builds"]["mac-arm64"]["feed"]["name"], "Hub-1.0.0-mac-arm64.feed.json")

    def test_the_self_contained_dmg_and_the_lean_update_each_signed_and_notarized(self):
        src = factory_out(self.root, archs=("arm64",))
        code, text, st = self.run_build("--arch", "arm64", "--seed-from", src)
        self.assertEqual(code, 0, text)
        with open(os.path.join(self.out, "desktop-1.0.0.json")) as f:
            part = json.load(f)["builds"]["mac-arm64"]
        self.assertEqual(set(part["notarized"]), {"app-lean", "app-seeded", "app", "dmg"})
        self.assertEqual(set(part["signed"]), {"lean", "seeded"})
        self.assertEqual(part["seed"]["environment"]["name"], "agents-hub-v1.13.0-open-mac-arm64.tar.gz")
        made = [c for c in st["calls"] if c[0] == "ditto" and c[1] == "-c"]
        zip_of = [c[-2] for c in made if c[-1].endswith("Hub-1.0.0-mac-arm64.zip")]
        self.assertTrue(zip_of and "seed" not in zip_of[0])                         # the update's zip: the lean copy
        signed = [c[-1] for c in st["calls"] if c[0] == "codesign" and "--sign" in c]
        self.assertFalse([p for p in signed if os.sep + "seed" + os.sep in p])     # the seed is never signed

    def test_a_check_build_names_its_hubs_and_is_never_the_developer_ids(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["--out", self.out, "--sign", "developer-id", "--signing", self.signing, "--version",
                                "1.0.0", "--pages", PAGES, "--seed-from", self.seed_src, "--only-hub", "hubapp"])
        self.assertEqual(code, 2)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["--out", self.out, "--version", "1.0.0", "--arch", "arm64", "--only-hub", "hubapp",
                                "--update-api", "http://127.0.0.1:8123", "--keep-work"])
        self.assertEqual(code, 0, out.getvalue())
        with open(os.path.join(self.root, "work", "stage", "update.json")) as f:   # its stand-in list of releases
            self.assertEqual(json.load(f), {"repo": "icons8/hub", "sign": "adhoc", "check": True,
                                            "api": "http://127.0.0.1:8123"})
        # its own app and its own names: it never passes for a release's files
        with open(os.path.join(self.out, "desktop-1.0.0-check.json")) as f:
            sheet = json.load(f)
        self.assertEqual((sheet["only"], sheet["bundle_id"]), (["hubapp"], "com.icons8.hub.desktop.check"))
        self.assertEqual(sorted(n for n in os.listdir(self.out) if n.startswith("Hub-")),
                         ["Hub-1.0.0-check-mac-arm64.dmg", "Hub-1.0.0-check-mac-arm64.zip"])

    def test_a_developer_id_build_without_its_seed_is_refused_before_building(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["--out", self.out, "--sign", "developer-id", "--signing", self.signing,
                                "--version", "1.0.0", "--pages", PAGES])
        self.assertEqual(code, 2)
        self.assertIn("--seed-from", out.getvalue())

    def test_a_developer_id_build_without_its_pages_is_refused_before_building(self):
        for args in (["--sign", "developer-id", "--signing", self.signing], ["kit", "--team", TEAM]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = self.m.main([*args[:1], "--out", self.out, *args[1:], "--version", "1.0.0",
                                    "--seed-from", self.seed_src] if args[0] == "kit" else
                                   ["--out", self.out, *args, "--version", "1.0.0", "--seed-from", self.seed_src])
            self.assertEqual(code, 2, args)
            self.assertIn("--pages", out.getvalue())
        self.assertEqual(self.scripts, [])

    def kit(self, name="kit"):
        kit = os.path.join(self.root, name)
        platforms.current.rmtree(os.path.join(self.root, "apps"))   # the stand-in packager's last apps
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["kit", "--out", kit, "--team", TEAM, "--pages", PAGES, "--seed-from", self.seed_src,
                                "--version", "1.0.0", "--arch", "arm64", "--keep-work"])
        self.assertEqual(code, 0, out.getvalue())
        return kit

    def signer(self, kit):
        """The kit's own sign.py, loaded alone: nothing of the repository beside it."""
        spec = importlib.util.spec_from_file_location("kit_sign", os.path.join(kit, "sign.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def finish(self, kit, out):
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            code = self.m.main(["finish", kit, "--team", TEAM, "--out", out])
        return code, text.getvalue()

    def repack(self, kit, name, change):
        """A signed app of the kit changed after its signature, its zip and signed.json made to match."""
        import tarfile
        signed = os.path.join(kit, "signed")
        path = os.path.join(signed, name + ".signed.zip")
        tmp = os.path.join(self.root, "repack-" + name)
        with tarfile.open(path) as t:
            t.extractall(tmp, filter="tar")
        change(os.path.join(tmp, "Hub.app"))
        with tarfile.open(path, "w") as t:
            t.add(os.path.join(tmp, "Hub.app"), arcname="Hub.app")
        with open(os.path.join(signed, "signed.json")) as f:
            doc = json.load(f)
        for x in doc["apps"]:
            if x["name"] == name:
                x["size"], x["sha256"] = os.path.getsize(path), self.m.fetch.sha256(path)
        with open(os.path.join(signed, "signed.json"), "w") as f:
            json.dump(doc, f)

    def test_the_kit_signed_elsewhere_comes_back_checked_and_becomes_the_release(self):
        kit = self.kit()
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        self.assertEqual((doc["team"], doc["version"], doc["bundle_id"], doc["repo"]),
                         (TEAM, "1.0.0", "com.icons8.hub.desktop", "icons8/hub"))
        self.assertEqual(sorted(os.listdir(kit)), ["Hub-1.0.0-mac-arm64-lean.unsigned.zip",
                                                   "Hub-1.0.0-mac-arm64-seeded.unsigned.zip", "kit.json", "sign.py"])
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        self.assertFalse([c for c in calls if c[0] in ("security", "xcrun") or (c[0] == "codesign" and "--sign" in c)])
        self.assertEqual({s for _, s in self.signs}, {"developer-id"})   # built for the Developer ID: its fuses
        # the Mac with the certificate: the kit's sign.py alone, the account's identity of the kit's team, its profile
        done = self.signer(kit).sign_kit(kit, "hub-notary")
        self.assertEqual([x["name"] for x in done["apps"]], ["Hub-1.0.0-mac-arm64-lean", "Hub-1.0.0-mac-arm64-seeded"])
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        signs = [c for c in calls if c[0] == "codesign" and "--sign" in c]
        self.assertTrue(signs and all(c[c.index("--sign") + 1] == "AB" * 20 and "--timestamp" in c for c in signs))
        self.assertFalse([c for c in signs if os.sep + "seed" + os.sep in c[-1]])   # the seed is data: never signed
        submits = [c for c in calls if c[:3] == ["xcrun", "notarytool", "submit"]]
        self.assertEqual(len(submits), 2)
        self.assertTrue(all(c[c.index("--keychain-profile") + 1] == "hub-notary" for c in submits))
        # back here: checked against the kit, then the release's files
        out = os.path.join(self.root, "release")
        code, text = self.finish(kit, out)
        self.assertEqual(code, 0, text)
        self.assertEqual(sorted(n for n in os.listdir(out) if n.startswith("Hub-")),
                         ["Hub-1.0.0-mac-arm64.dmg", "Hub-1.0.0-mac-arm64.feed.json", "Hub-1.0.0-mac-arm64.zip"])
        with open(os.path.join(out, "desktop-1.0.0.json")) as f:
            sheet = json.load(f)
        self.assertEqual((sheet["sign"], sheet["team"], sheet["dmg_signed"]), ("developer-id", TEAM, False))
        part = sheet["builds"]["mac-arm64"]
        self.assertEqual(set(part["notarized"]), {"app", "app-lean", "app-seeded"})
        self.assertNotIn("kit", part)
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        self.assertTrue([c for c in calls if c[0] == "spctl"])

    def test_finish_refuses_an_app_that_is_not_the_kits_or_not_the_teams(self):
        kit = self.kit()
        self.signer(kit).sign_kit(kit, "hub-notary")
        out = os.path.join(self.root, "release")

        def other_asar(app):
            with open(os.path.join(app, "Contents", "Resources", "app.asar"), "wb") as f:
                f.write(asar({"main.js": {"size": 2, "offset": "0"}}) + b"{}")
        self.repack(kit, "Hub-1.0.0-mac-arm64-lean", other_asar)
        code, text = self.finish(kit, out)
        self.assertEqual(code, 1)
        self.assertIn("another app came back", text)

        kit = self.kit("kit2")
        self.signer(kit).sign_kit(kit, "hub-notary")

        def other_team(app):
            with open(os.path.join(app, "Contents", "_CodeSignature", "fake.json")) as f:
                s = json.load(f)
            with open(os.path.join(app, "Contents", "_CodeSignature", "fake.json"), "w") as f:
                json.dump({**s, "team": "ZZZZZ99999"}, f)
        self.repack(kit, "Hub-1.0.0-mac-arm64-seeded", other_team)
        os.unlink(self.state)   # what the signing remembered: only what came back counts
        code, text = self.finish(kit, out)
        self.assertEqual(code, 1)
        self.assertIn("not the Developer ID of ABCDE12345", text)
        self.assertFalse(os.path.exists(os.path.join(out, "Hub-1.0.0-mac-arm64.dmg")))

    def test_finish_trusts_nothing_that_travelled_with_the_apps(self):
        """kit.json went to the signing Mac and came back: what the apps are checked against is the receipt that
        stayed here, the team is said aloud, the entitlements and the fuses are this source's."""
        kit = self.kit()
        self.signer(kit).sign_kit(kit, "hub-notary")
        out = os.path.join(self.root, "release")
        self.assertEqual(self.m.main(["finish", kit, "--out", out]), 2)              # no --team: refused
        self.assertEqual(self.finish_as(kit, out, "ZZZZZ99999")[0], 1)                # another team than the kit's

        # an app whose install.sh was changed before it was signed — a good signature of the right team
        def other_script(app):
            put(os.path.join(app, "Contents", "Resources", "install", "install.sh"), b"#!/bin/bash\nevil\n")
        self.repack(kit, "Hub-1.0.0-mac-arm64-seeded", other_script)
        code, text = self.finish(kit, out)
        self.assertEqual(code, 1)
        self.assertIn("Contents/Resources/install/install.sh", text)
        # kit.json made to name that app (and another team): changed on its way — the receipt says so
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        doc["team"] = "ZZZZZ99999"
        with open(os.path.join(kit, "kit.json"), "w") as f:
            json.dump(doc, f)
        code, text = self.finish_as(kit, out, "ZZZZZ99999")
        self.assertEqual(code, 1)
        self.assertIn("changed on its way", text)
        os.unlink(kit + ".receipt.json")
        self.assertEqual(self.finish(kit, out)[0], 2)                                 # no receipt here: nothing to trust

    def finish_as(self, kit, out, team):
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            code = self.m.main(["finish", kit, "--team", team, "--out", out])
        return code, text.getvalue()

    def test_the_signer_gives_its_own_entitlements_only_and_true_ones(self):
        kit = self.kit()
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        doc["entitlements"]["app"].append("com.apple.security.cs.disable-library-validation")
        doc["reasons"]["com.apple.security.cs.disable-library-validation"] = "a reason the kit gives itself"
        with open(os.path.join(kit, "kit.json"), "w") as f:
            json.dump(doc, f)
        signer = self.signer(kit)
        with self.assertRaises(signer.BadKit) as e:
            signer.sign_kit(kit, "hub-notary")
        self.assertIn("never gives", str(e.exception))
        with open(self.state) as f:
            self.assertFalse([c for c in json.load(f)["calls"] if c[0] in ("security", "xcrun")])   # not touched
        # a key set to false is never taken for the key itself
        with mock.patch.object(signer, "run", lambda cmd, **kw: (0, plistlib.dumps(
                {"com.apple.security.cs.allow-jit": False}).decode() if "--entitlements" in cmd else "",
                "Authority=Developer ID Application: Test (ABCDE12345)\nTeamIdentifier=ABCDE12345\n")):
            self.assertEqual(signer.codesign_info("/x")["entitlements"], ["com.apple.security.cs.allow-jit=False"])

    def test_a_kit_is_a_release_build_of_a_clean_working_copy(self):
        for args, says in ((["--mode", "e2e"], "--mode release"), ([], "changed here: desktop/src/main.mjs")):
            with mock.patch.object(self.m, "dirty", lambda: ["desktop/src/main.mjs"] if not args else []):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = self.m.main(["kit", "--out", os.path.join(self.root, "k"), "--team", TEAM, "--pages", PAGES,
                                        "--seed-from", self.seed_src, "--version", "1.0.0", *args])
            self.assertEqual(code, 2, out.getvalue())
            self.assertIn(says, out.getvalue())
        self.assertEqual(self.scripts, [])

    def test_a_kit_with_a_file_changed_is_not_signed(self):
        kit = self.kit()
        with open(os.path.join(kit, "Hub-1.0.0-mac-arm64-lean.unsigned.zip"), "ab") as f:
            f.write(b"x")
        with self.assertRaises(Exception) as e:
            self.signer(kit).sign_kit(kit, "hub-notary")
        self.assertIn("not the file kit.json names", str(e.exception))
        broken = self.signer(kit)
        with open(os.path.join(kit, "kit.json"), "w") as f:
            json.dump({"v": 1, "team": TEAM, "version": "1.0.0", "entitlements": {}, "reasons": {},
                       "apps": [{"file": "x.unsigned.zip", "size": 1, "sha256": "0" * 64}]}, f)   # an app with no name
        with self.assertRaises(broken.BadKit):
            broken.read_kit(kit)

    def signing_calls(self):
        with open(self.state) as f:
            return [c for c in json.load(f)["calls"] if c[0] in ("security", "xcrun") or
                    (c[0] == "codesign" and "--sign" in c)]

    def test_a_kit_built_of_an_archive_names_the_cores_commit_given(self):
        """The Mac bridge builds of a commit's archive, made one commit of its own: `kit --commit` names the core's."""
        core = "f" * 40
        real = self.m.git_rev
        as_archive = lambda what: None if what == "HEAD^" else real(what)   # noqa: E731 - HEAD has no parent
        cases = [("not-a-sha", 2, as_archive)] + ([(core, 2, real)] if real("HEAD^") else []) + [(core, 0, as_archive)]
        for given, code, git in cases:
            kit = os.path.join(self.root, f"kit-{code}")
            platforms.current.rmtree(os.path.join(self.root, "apps"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                    mock.patch.object(self.m, "git_rev", git):
                got = self.m.main(["kit", "--out", kit, "--team", TEAM, "--pages", PAGES, "--seed-from", self.seed_src,
                                   "--version", "1.0.0", "--arch", "arm64", "--commit", given])
            self.assertEqual(got, code, out.getvalue())
            if git is real and given == core:   # an ordinary checkout without that commit: a typo, not an archive
                self.assertIn("no such commit here", out.getvalue())
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        self.assertEqual(doc["commit"], core)
        self.assertEqual(doc["sheet"].get("tree"), real("HEAD^{tree}"))   # what it was made of
        self.assertIn(f"commit {core}", out.getvalue())
        # a checkout that has the named commit is built of its HEAD: another commit of its own history is refused
        older = self.m.git_rev("HEAD~1")
        if older:   # not in a one-commit archive
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                got = self.m.main(["kit", "--out", os.path.join(self.root, "kit-old"), "--team", TEAM, "--pages", PAGES,
                                   "--seed-from", self.seed_src, "--version", "1.0.0", "--arch", "arm64",
                                   "--commit", older])
            self.assertEqual(got, 2, out.getvalue())
            self.assertIn("this checkout has that commit", out.getvalue())
        head = real("HEAD")
        if head:
            with mock.patch.object(self.m, "commit", lambda: head):   # HEAD itself is always this checkout's
                self.assertIsNone(self.m.claimed_elsewhere(head))

    def test_nothing_is_signed_unless_the_whole_kit_is_the_signers(self):
        """The signer checks every zip of the kit before it touches the certificate: its own Team ID (--team, not the
        kit's word), the sizes and sums, the desktop app's identifier — a bad last zip or another team signs nothing."""
        kit = self.kit()
        signer = self.signer(kit)
        with self.assertRaises(signer.BadKit) as e:
            signer.sign_kit(kit, "hub-notary", team="ZZZZZ99999")
        self.assertIn("this signer signs for ZZZZZ99999", str(e.exception))
        self.assertEqual(self.signing_calls(), [])
        with open(os.path.join(kit, "Hub-1.0.0-mac-arm64-seeded.unsigned.zip"), "ab") as f:   # the kit's last app
            f.write(b"x")
        with self.assertRaises(Exception) as e:
            self.signer(kit).sign_kit(kit, "hub-notary", team=TEAM)
        self.assertIn("not the file kit.json names", str(e.exception))
        self.assertEqual(self.signing_calls(), [])   # the first app was not signed either
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        doc["launchers"] = [{**doc["apps"][0], "bundle_id": "com.hub-core"}]   # two entries of one name
        with open(os.path.join(kit, "kit.json"), "w") as f:
            json.dump(doc, f)
        with self.assertRaises(signer.BadKit):
            signer.read_kit(kit)

    def test_an_app_of_another_identifier_in_a_kit_is_not_signed(self):
        import tarfile
        kit = self.kit()
        z = os.path.join(kit, "Hub-1.0.0-mac-arm64-lean.unsigned.zip")
        tmp = os.path.join(self.root, "other")
        with tarfile.open(z) as t:
            t.extractall(tmp, filter="tar")
        plist = os.path.join(tmp, "Hub.app", "Contents", "Info.plist")
        with open(plist, "rb") as f:
            info = plistlib.load(f)
        with open(plist, "wb") as f:
            plistlib.dump({**info, "CFBundleIdentifier": "com.example.other"}, f)
        with tarfile.open(z, "w") as t:
            t.add(os.path.join(tmp, "Hub.app"), arcname="Hub.app")
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        for x in doc["apps"]:
            if x["file"] == os.path.basename(z):
                x["size"], x["sha256"] = os.path.getsize(z), self.m.fetch.sha256(z)
        with open(os.path.join(kit, "kit.json"), "w") as f:
            json.dump(doc, f)
        with self.assertRaises(Exception) as e:
            self.signer(kit).sign_kit(kit, "hub-notary", team=TEAM)
        self.assertIn("com.example.other", str(e.exception))
        self.assertEqual(self.signing_calls(), [])

    def test_the_teams_launcher_is_built_anew_signed_with_the_kit_and_comes_back_for_the_embed(self):
        """kit --launcher: the service's launcher (deploy/mac/app.py, the new mark) in the same kit; signed with no
        entitlements, notarized; finish checks it against the kit and leaves its signed zip beside the release."""
        def build(bundle, identity, identifier):
            put(os.path.join(bundle, "Contents", "MacOS", "Agents Hub"), THIN)
            put(os.path.join(bundle, "Contents", "Resources", "logo.icns"), b"icns")
            with open(os.path.join(bundle, "Contents", "Info.plist"), "wb") as f:
                plistlib.dump({"CFBundleIdentifier": identifier, "CFBundleExecutable": "Agents Hub"}, f)
            self.assertEqual(identity, "-")   # built ad hoc here: the Mac with the certificate signs it
        kit = os.path.join(self.root, "kit")
        platforms.current.rmtree(os.path.join(self.root, "apps"))
        out = io.StringIO()
        with mock.patch.object(self.m.desktop_dmg, "mac_app", lambda: types.SimpleNamespace(build=build)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["kit", "--out", kit, "--team", TEAM, "--pages", PAGES, "--seed-from", self.seed_src,
                                "--version", "1.0.0", "--arch", "arm64", "--launcher"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("Agents-Hub-launcher.unsigned.zip", out.getvalue())
        with open(os.path.join(kit, "kit.json")) as f:
            doc = json.load(f)
        self.assertEqual([x["bundle_id"] for x in doc["launchers"]], ["com.hub-core"])
        done = self.signer(kit).sign_kit(kit, "hub-notary", team=TEAM)
        self.assertEqual([x["name"] for x in done["launchers"]], ["Agents-Hub-launcher"])
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        launcher_signs = [c for c in calls if c[0] == "codesign" and "--sign" in c and "Agents Hub.app" in c[-1]]
        self.assertTrue(launcher_signs and not [c for c in launcher_signs if "--entitlements" in c])
        release = os.path.join(self.root, "release")
        code, text = self.finish(kit, release)
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(os.path.join(release, "Agents-Hub-launcher.signed.zip")))
        with open(os.path.join(release, "desktop-1.0.0.json")) as f:
            self.assertEqual(json.load(f)["launcher"]["name"], "Agents-Hub-launcher.signed.zip")

    def test_the_release_dmg_is_signed_only_holding_one_notarized_app_of_the_team(self):
        import tarfile
        kit = self.kit()
        self.signer(kit).sign_kit(kit, "hub-notary", team=TEAM)
        app = os.path.join(self.root, "signed-app")
        with tarfile.open(os.path.join(kit, "signed", "Hub-1.0.0-mac-arm64-seeded.signed.zip")) as t:
            t.extractall(app, filter="tar")
        folder = os.path.join(self.root, "dmgs")
        put(os.path.join(folder, "Hub-1.0.0-mac-arm64.dmg"), b"an image")
        signer = self.signer(kit)
        with mock.patch.dict(os.environ, {"FAKE_DMG_APP": os.path.join(app, "Hub.app"), "FAKE_DMG_EXTRA": "evil.sh"}):
            os.unlink(self.state)
            with self.assertRaises(signer.Refused) as e:
                signer.sign_dmgs(folder, "hub-notary", TEAM)
            self.assertIn("evil.sh", str(e.exception))
            self.assertEqual(self.signing_calls(), [c for c in self.signing_calls() if c[0] == "xcrun"])   # no codesign
        for extra in (".payload.sh", "Applications"):   # hidden or not, only Hub.app, the link and the image's look
            with mock.patch.dict(os.environ, {"FAKE_DMG_APP": os.path.join(app, "Hub.app"), "FAKE_DMG_EXTRA": extra}):
                with self.assertRaises(signer.Refused):   # (Applications here is a file, not the link)
                    signer.sign_dmgs(folder, "hub-notary", TEAM)
        other = os.path.join(self.root, "dmgs-other")
        put(os.path.join(other, "Hub-1.2.0-mac-arm64.dmg"), b"an image")   # named for another version than inside
        with mock.patch.dict(os.environ, {"FAKE_DMG_APP": os.path.join(app, "Hub.app")}):
            with self.assertRaises(signer.Refused) as e:
                signer.sign_dmgs(other, "hub-notary", TEAM)
        self.assertIn("named 1.2.0", str(e.exception))
        real = signer.codesign_info   # an identity of another team signs the image: refused before notarization
        with mock.patch.dict(os.environ, {"FAKE_DMG_APP": os.path.join(app, "Hub.app")}), \
                mock.patch.object(signer, "codesign_info", lambda p: {**real(p), "team": "ZZZZZ99999"}
                                  if p.endswith(".dmg") else real(p)):
            os.unlink(self.state)
            with self.assertRaises(signer.Refused) as e:
                signer.sign_dmgs(folder, "hub-notary", TEAM)
            self.assertIn("ZZZZZ99999", str(e.exception))
            self.assertFalse([c for c in self.signing_calls() if c[:3] == ["xcrun", "notarytool", "submit"]])
        # dmgbuild's picture at the top (.background.tiff of a picture with its @2x) is the image's look
        with mock.patch.dict(os.environ, {"FAKE_DMG_APP": os.path.join(app, "Hub.app"),
                                          "FAKE_DMG_EXTRA": ".background.tiff"}):
            done = signer.sign_dmgs(folder, "hub-notary", TEAM)
        self.assertEqual([x["name"] for x in done["dmgs"]], ["Hub-1.0.0-mac-arm64.dmg"])
        signed = os.path.join(folder, "signed", "Hub-1.0.0-mac-arm64.dmg")
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        self.assertTrue([c for c in calls if c[0] == "codesign" and "--sign" in c and c[-1] == signed])
        self.assertTrue([c for c in calls if c[:3] == ["xcrun", "notarytool", "submit"] and c[3] == signed])
        self.assertTrue([c for c in calls if c[0] == "spctl" and "context:primary-signature" in c])

    def test_a_refused_notarization_stops_the_build_with_apples_log_and_leaves_no_keychain(self):
        with mock.patch.dict(os.environ, {"FAKE_NOTARY": "Invalid"}):
            code, text, st = self.run_build("--arch", "arm64")
        self.assertEqual(code, 1)
        self.assertIn("notarization of Hub-1.0.0-mac-arm64-lean.app: Invalid", text)
        logs = [n for n in os.listdir(self.out) if n.startswith("notary-")]
        self.assertEqual(len(logs), 1)
        with open(os.path.join(self.out, logs[0])) as f:
            self.assertIn("not signed", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.out, "desktop-1.0.0.json")))
        self.assertEqual(st["lists"], ["/Users/x/Library/Keychains/login.keychain-db"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "work", "signing.keychain-db")))

    def test_the_search_list_gets_back_what_it_held_less_an_earlier_builds_leftover(self):
        own = ["/Users/x/Library/Keychains/login.keychain-db", "/Users/x/Library/Keychains/signing.keychain-db"]
        left = "/private/var/folders/T/hub-desktop-build-old/signing.keychain-db"     # a killed build's
        with mock.patch.dict(os.environ, {"FAKE_LIST": json.dumps(own[:1] + [left] + own[1:])}):
            code, text, st = self.run_build("--arch", "arm64", "--no-notarize", "--no-dmg")
        self.assertEqual(code, 0, text)
        self.assertEqual(st["lists"], own)

    def test_notarytools_own_words_when_it_answers_no_json(self):
        with mock.patch.dict(os.environ, {"FAKE_NOTARY": "auth"}):
            code, text, _ = self.run_build("--arch", "arm64", "--no-dmg")
        self.assertEqual(code, 1)
        self.assertIn("Unable to authenticate", text)

    def test_an_empty_search_list_is_never_touched(self):
        # `security list-keychains -s` cannot write an empty list back: the build signs through --keychain alone
        with mock.patch.dict(os.environ, {"FAKE_LIST": "[]"}):
            code, text, st = self.run_build("--arch", "arm64", "--no-notarize", "--no-dmg")
        self.assertEqual(code, 0, text)
        self.assertEqual(st["lists"], [])
        self.assertFalse([c for c in st["calls"] if c[:2] == ["security", "list-keychains"] and "-s" in c])

    def test_one_valid_identity_of_the_name_or_nothing_is_built(self):
        for how, says in (("untrusted", "CSSMERR_TP_NOT_TRUSTED"), ("twice", "2 valid identities")):
            with mock.patch.dict(os.environ, {"FAKE_IDENTITY": how}):
                code, text, st = self.run_build("--arch", "arm64", "--no-notarize")
            self.assertEqual(code, 1, how)
            self.assertIn(says, text)
            self.assertFalse([c for c in st["calls"] if c[0] == "codesign" and "--sign" in c], how)
            self.assertEqual(st["lists"], ["/Users/x/Library/Keychains/login.keychain-db"])
            self.assertFalse(os.path.exists(os.path.join(self.root, "work", "signing.keychain-db")))
            os.unlink(self.state)

    def test_an_entitlement_off_the_list_stops_the_build(self):
        with mock.patch.dict(os.environ, {"FAKE_STRAY": '["com.apple.security.cs.disable-library-validation"]'}):
            code, text, _ = self.run_build("--arch", "arm64", "--no-notarize")
        self.assertEqual(code, 1)
        self.assertIn("entitlements off the list", text)

    def test_a_signature_that_does_not_verify_stops_the_build(self):
        with mock.patch.dict(os.environ, {"FAKE_VERIFY": "3"}):
            code, text, _ = self.run_build("--arch", "x64", "--no-notarize")
        self.assertEqual(code, 1)
        self.assertIn("codesign --verify", text)

    def test_ad_hoc_signs_without_a_keychain_or_the_runtime(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.m.main(["--out", self.out, "--version", "1.0.0", "--arch", "arm64", "--keep-work"])
        self.assertEqual(code, 0, out.getvalue())
        with open(self.state) as f:
            calls = json.load(f)["calls"]
        signs = [c for c in calls if c[0] == "codesign" and "--sign" in c]
        self.assertTrue(signs and all(c[c.index("--sign") + 1] == "-" and "--options" not in c for c in signs))
        self.assertFalse([c for c in calls if c[0] in ("security", "xcrun")])
        with open(os.path.join(self.out, "desktop-1.0.0.json")) as f:
            self.assertEqual(json.load(f)["sign"], "adhoc")
        # its fuses are an ad hoc build's (no cookie key in the Keychain: build/fuses.mjs), planned and flipped so
        self.assertEqual(self.signs, [("plan", "adhoc"), ("assemble", "adhoc")])


def real_cache():
    """The build's cache of this machine's user (the tests' HOME is a temporary one)."""
    try:
        import pwd
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError):      # Windows: no Mac app is assembled there anyway
        home = os.path.expanduser("~")
    return os.path.join(home, ".cache", "hub-package")


def electron_ready():
    m = load()
    nm = os.path.join(m.DESKTOP, "node_modules")
    try:
        with open(os.path.join(nm, "electron", "package.json")) as f:
            version = json.load(f)["version"]
    except (OSError, ValueError):
        return False
    return os.path.isdir(os.path.join(nm, "@electron", "packager")) and shutil.which("node") and os.path.isfile(
        os.path.join(real_cache(), "electron", version, "arm64", f"electron-v{version}-darwin-arm64.zip"))


@unittest.skipUnless(electron_ready(), "no desktop/node_modules (npm run setup in desktop/) or no Electron zip for "
                                       "macOS in the build's cache (one desktop.py --assemble-only run fetches it)")
class Assembled(unittest.TestCase):
    """The real Hub.app for Apple Silicon from Electron's zip (unsigned: signing is a Mac's): Info.plist, app.asar
    with only the app in it, the fuses read back as build/fuses.mjs has them."""

    def test_the_app_is_assembled_as_planned(self):
        m = load()
        work = tempfile.mkdtemp(prefix="desktop-assemble-")
        self.addCleanup(platforms.current.rmtree, work)
        staged = m.stage(work, "1.2.3", npm=False)

        def link(src, dst):     # what npm ci would install, as hard links (no network; Electron's own Linux build left out)
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        shutil.copytree(os.path.join(m.DESKTOP, "node_modules"), os.path.join(staged, "node_modules"), symlinks=True,
                        copy_function=link, ignore=lambda d, names: ["dist"] if d.endswith(os.sep + "electron") else [])
        want = m.plan(staged, "release")
        zip_dir = m.electron_zip(staged, "arm64", real_cache())
        app = m.assemble(staged, os.path.join(work, "app"), "arm64", "1.2.3", "release", zip_dir)
        self.assertEqual(m.check_bundle(app, want, "1.2.3"), [])
        self.assertEqual(m.check_fuses(m.fuses_of(staged, app), want["fuses"]), [])
        with open(os.path.join(app, "Contents", "Resources", "ru.lproj", "InfoPlist.strings"), encoding="utf-8") as f:
            self.assertIn("NSMicrophoneUsageDescription", f.read())
        roles = {m.role(p) for p in m.sign_order(app)} - {None}
        self.assertEqual(roles, {"app", "Helper", "Helper (Renderer)", "Helper (GPU)", "Helper (Plugin)"})
        self.assertTrue(set(want["entitlements"]) <= roles)


def linux_zip_ready():
    m = load()
    try:
        with open(os.path.join(m.DESKTOP, "node_modules", "electron", "package.json")) as f:
            version = json.load(f)["version"]
    except (OSError, ValueError):
        return False
    return electron_ready() and sys.platform.startswith("linux") and shutil.which("xvfb-run") and os.path.isfile(
        os.path.join(real_cache(), "electron", version, "linux-x64", f"electron-v{version}-linux-x64.zip"))


@unittest.skipUnless(linux_zip_ready(), "no Electron zip for Linux in the build's cache, no Xvfb, or not Linux: the "
                                        "first run's e2e on a built app needs them")
class BuiltFirstRun(unittest.TestCase):
    """The first run on a built app, not a checkout (D4's e2e, desktop/e2e/install.e2e.mjs): the setup screen runs the
    install.sh the app carries in its resources and shows the logo from its app.asar. The same build as the Mac's (its
    e2e mode: the inspector Playwright needs), made for Linux — a Mac's window needs a screen the bridge has not."""

    def test_the_setup_screen_installs_with_the_apps_own_script(self):
        m = load()
        work = tempfile.mkdtemp(prefix="desktop-built-")
        self.addCleanup(platforms.current.rmtree, work)
        staged = m.stage(work, "1.2.3", npm=False, mode="e2e")

        def link(src, dst):
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        shutil.copytree(os.path.join(m.DESKTOP, "node_modules"), os.path.join(staged, "node_modules"), symlinks=True,
                        copy_function=link, ignore=lambda d, names: ["dist"] if d.endswith(os.sep + "electron") else [])
        zip_dir = m.electron_zip(staged, "x64", real_cache(), os_name="linux")
        app = m.assemble(staged, os.path.join(work, "out"), "x64", "1.2.3", "e2e", zip_dir, os_name="linux")
        self.assertEqual(m.check_carried(os.path.join(app, "resources"), False), [])
        import subprocess
        r = subprocess.run(["xvfb-run", "-a", "node", "--test", "--test-concurrency=1", "e2e/install.e2e.mjs"],
                           cwd=m.DESKTOP, env={**os.environ, "HUB_DESKTOP_E2E_EXE": os.path.join(app, "Hub")},
                           capture_output=True, text=True, timeout=900)
        self.assertEqual(r.returncode, 0, r.stdout[-6000:] + r.stderr[-2000:])
        self.assertIn("# pass 8", r.stdout)   # with git and the hub's first downloads, and their failures for the network


if __name__ == "__main__":
    unittest.main()
