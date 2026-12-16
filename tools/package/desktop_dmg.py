"""The desktop app's update zip and .dmg (tools/package/desktop.py, step 6), on a Mac.

- the update's zip: ditto, the form Squirrel.Mac takes;
- the .dmg: dmgbuild (pure Python, MIT) from the wheels pinned here by sha256 — the app, a link to Applications and the
  picture of tools/package/mac/; a copy of the app taken out of the image must keep its signature;
- the app's icon: deploy/mac/app.py make_icon (sips, iconutil) from the core's favicon.svg.
The stdlib only (dmgbuild comes as checked wheels)."""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import fetch  # noqa: E402
from desktop_sign import NAME, run  # noqa: E402

DMGBUILD = [   # dmgbuild and what it imports; pure Python, MIT
    {"key": "dmgbuild", "name": "dmgbuild-1.6.7-py3-none-any.whl", "size": 34853,
     "sha256": "37ee5771c377beb3203d9164aae8046ffed8531c06edf9227f5788b3c599b1bf",
     "url": "https://files.pythonhosted.org/packages/6c/4a/8812638bba991a55a4b670806ab9cf60207077401893bb308eb1b04f288c/"
            "dmgbuild-1.6.7-py3-none-any.whl"},
    {"key": "ds_store", "name": "ds_store-1.3.3-py3-none-any.whl", "size": 16292,
     "sha256": "b92a371efbf1b4ccce2a04d1ed13fceacc4736c81ba09cf5aefb74c088160a35",
     "url": "https://files.pythonhosted.org/packages/66/c0/718a4132306ff8ff052f2c40595f45595993b480409400d55b07f3842d45/"
            "ds_store-1.3.3-py3-none-any.whl"},
    {"key": "mac_alias", "name": "mac_alias-2.2.3-py3-none-any.whl", "size": 21127,
     "sha256": "7362b521d2132ef92f606a37abfed5fcd849ceb2f28b6f9743e014b02af92f0d",
     "url": "https://files.pythonhosted.org/packages/13/20/103f4e4a6e8a524ea92eee7d938c6133d0b129aa999a50f8648ad126c728/"
            "mac_alias-2.2.3-py3-none-any.whl"},
]
WINDOW = (720, 480)
ICONS = {NAME + ".app": (180, 150), "Applications": (540, 150)}


def background(sign):
    """The .dmg's picture: a Developer ID app opens with no question, an ad hoc one (a stand's) needs "Open Anyway"."""
    return os.path.join(HERE, "mac", f"desktop-{'signed' if sign == 'developer-id' else 'adhoc'}.png")


def mac_app():
    """deploy/mac/app.py as a module (its make_icon): the launcher's own code, one icon recipe for both bundles."""
    spec = importlib.util.spec_from_file_location("mac_deploy_app", os.path.join(REPO, "deploy", "mac", "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_icon(target):
    """The app's .icns from the core's favicon.svg (sips, iconutil: a Mac)."""
    mac_app().make_icon(os.path.join(REPO, "modules", "web", "favicon.svg"), target)
    return target


def make_zip(app, target):
    if os.path.exists(target):
        os.unlink(target)
    run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, target])
    return target


def make_dmg(app, target, cache, sign):
    wheels = [fetch.fetch(w, os.path.join(cache, "dmgbuild")) for w in DMGBUILD]
    sys.path[:0] = [w for w in wheels if w not in sys.path]
    import dmgbuild
    icns = os.path.join(app, "Contents", "Resources", "electron.icns")
    w, h = WINDOW
    settings_ = {"files": [app], "symlinks": {"Applications": "/Applications"},
                 "icon": icns if os.path.exists(icns) else None, "background": background(sign),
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
