"""The front of the open build's pages (tools/package/pages.py --desktop): index.html — the Mac app's download first,
the line for every system under it — and download/mac-<arch>/, a fixed address that sends to the .dmg of the newest
desktop-v<X.Y.Z> pre-release. README and other pages link the fixed address, so a new app release changes no text in
the repository; the pages are written whole by every release, so each one names the app's tag or says `none` (then
there is no front page and no download address, as before the app). The stdlib only."""
import html
import re

DESKTOP_TAG = re.compile(r"desktop-v(\d+\.\d+\.\d+)")   # as tools/package/upload.py takes it
REPO = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/releases/download/([A-Za-z0-9_.+-]+)")
ARCHES = (("arm64", "Apple silicon"), ("x64", "Intel"))
HERO = "media/hero.png"   # README's picture, from the core's tag of these pages (2560×1600)
HERO_ALT = ("Hub in a browser and on an iPhone: a list of agents and sessions on the left; in the chat a question card "
            "asks whether to publish a new page subtitle, with three answer buttons")


class Refused(Exception):
    """Not written: what is wrong, for a person."""


def desktop_tag(value):
    """--desktop: the app's release desktop-v<X.Y.Z> -> (tag, version), or None for `none`."""
    if value == "none":
        return None
    got = DESKTOP_TAG.fullmatch(value or "")
    if not got:
        raise Refused(f"--desktop {value!r}: the Mac app's release desktop-v<X.Y.Z>, or none")
    return value, got.group(1)


def published(desktop, assets, opener=None):
    """Both .dmg of the named release answer on GitHub — or Refused: the front page would send people to a 404
    (a release not out yet, or with one image missing). opener — urllib's, for a test."""
    if desktop is None:
        return
    got = REPO.fullmatch(assets)
    if not got:
        return   # site() says why
    import urllib.request
    open_ = opener or urllib.request.urlopen
    tag, version = desktop
    for arch, _ in ARCHES:
        url = dmg_url(f"{got.group(1)}/{got.group(2)}", tag, version, arch)
        try:
            with open_(urllib.request.Request(url, method="HEAD"), timeout=60) as r:
                ok = 200 <= r.status < 300
        except OSError as e:
            ok, why = False, str(e)
        else:
            why = f"HTTP {r.status}"
        if not ok:
            raise Refused(f"--desktop {tag}: {url} is not published ({why}) — publish the app's release first")


def dmg_url(repo, tag, version, arch):
    """The .dmg of the release, as tools/package/desktop.py names it."""
    return f"https://github.com/{repo}/releases/download/{tag}/Hub-{version}-mac-{arch}.dmg"


def redirect(url):
    """A page that sends to url at once, with a link for a browser that does not follow."""
    u = html.escape(url, quote=True)
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
            f"<meta http-equiv=\"refresh\" content=\"0; url={u}\">\n"
            f"<link rel=\"canonical\" href=\"{u}\">\n<title>Downloading Hub</title></head>\n"
            f"<body><p>Downloading Hub… If it does not start, <a href=\"{u}\">download it here</a>.</p></body></html>\n"
            ).encode()


STYLE = """:root{color-scheme:light dark;--bg:#fff;--fg:#1d1d1f;--mute:#6e6e73;--line:#d2d2d7;--code:#f5f5f7;
--btn:#1d1d1f;--btn-fg:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#161617;--fg:#f5f5f7;--mute:#a1a1a6;--line:#3a3a3c;--code:#1f1f21;
--btn:#f5f5f7;--btn-fg:#1d1d1f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,Helvetica,Arial,sans-serif}
main{max-width:640px;margin:0 auto;padding:64px 24px 48px}
h1{font-size:40px;line-height:1.1;margin:0 0 12px;letter-spacing:-.02em}
h2{font-size:18px;margin:40px 0 8px}
p{margin:0 0 16px}
.lead{font-size:19px;color:var(--mute)}
.get{display:flex;flex-wrap:wrap;gap:12px;margin:28px 0 8px}
.btn{display:inline-flex;flex-direction:column;justify-content:center;min-height:48px;padding:10px 20px;
border-radius:12px;text-decoration:none;font-weight:600;border:1px solid var(--btn)}
.btn small{font-weight:400;font-size:13px;opacity:.8}
.btn.main{background:var(--btn);color:var(--btn-fg)}
.btn.alt{color:var(--fg);border-color:var(--line)}
.btn:focus-visible{outline:2px solid var(--fg);outline-offset:3px}
.note{font-size:14px;color:var(--mute)}
.label{font-size:14px;font-weight:600;margin:16px 0 6px}
.shot{display:block;width:100%;height:auto;margin:32px 0 0;border-radius:12px;border:1px solid var(--line)}
pre{background:var(--code);border:1px solid var(--line);border-radius:12px;padding:12px 16px;
white-space:pre-wrap;overflow-wrap:anywhere;
font:14px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;margin:0 0 12px}
a{color:inherit}
footer{margin-top:48px;padding-top:16px;border-top:1px solid var(--line);font-size:14px;color:var(--mute)}
@media (max-width:480px){main{padding-top:40px}h1{font-size:32px}.btn{flex:1 1 100%}}"""


def front(repo, core, base, tag, version):
    """index.html: the app first, then the line (core — the core's tag of these pages, where README's picture is)."""
    e = lambda s: html.escape(s, quote=True)   # noqa: E731 - one place for both quotes
    home = f"https://github.com/{repo}"
    first, second = ARCHES
    buttons = (f"<a class=\"btn main\" href=\"download/mac-{first[0]}/\">Download for macOS"
               f"<small>{first[1]}, version {e(version)}</small></a>\n"
               f"<a class=\"btn alt\" href=\"download/mac-{second[0]}/\">macOS on {second[1]}"
               f"<small>Version {e(version)}</small></a>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hub by Icons8</title>
<meta name="description" content="Run a fleet of Claude Code or Codex sessions from one page on your own computer.">
<style>{STYLE}</style></head>
<body><main>
<h1>Hub by Icons8</h1>
<p class="lead">Run a fleet of Claude Code or Codex sessions from one page on your own computer.</p>
<div class="get">
{buttons}
</div>
<p class="note">An early version (alpha), macOS 13.5 or later. <a href="{e(home)}/releases/tag/{e(tag)}">Release notes
and all files</a></p>
<img class="shot" src="{e(home)}/raw/{e(core)}/{HERO}" width="2560" height="1600" alt="{e(HERO_ALT)}">
<h2>Linux, Windows, or without the app</h2>
<p>One line in a terminal installs the same hub.</p>
<p class="label">macOS and Linux</p>
<pre>curl -fsSL {e(base)}/install.sh | bash</pre>
<p class="label">Windows, in PowerShell</p>
<pre>irm {e(base)}/install.ps1 | iex</pre>
<footer><a href="{e(home)}">Source code, documentation and security notes on GitHub</a></footer>
</main></body></html>
""".encode()


def site(desktop, assets, base):
    """{relative path: bytes} of the front for desktop_tag's (tag, version), or {} for None. assets — the release's
    files on GitHub (pages.py --assets): the repository the app's releases are in."""
    if desktop is None:
        return {}
    got = REPO.fullmatch(assets)
    if not got:
        raise Refused("--desktop: the release's files are not on a GitHub release (--assets), so there is no "
                      "repository for the app's download")
    repo = f"{got.group(1)}/{got.group(2)}"
    tag, version = desktop
    pages = {"index.html": front(repo, got.group(3), base, tag, version)}
    for arch, _ in ARCHES:
        pages[f"download/mac-{arch}/index.html"] = redirect(dmg_url(repo, tag, version, arch))
    return pages
