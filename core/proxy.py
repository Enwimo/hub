"""Proxy policy at the last merge of a launch environment.

No entry means exactly the old environment of that caller. In particular a Claude setting can be in
a session's environment without being in the supervisor's. Never put the address in hub.json, the fold
or a page response. The private file is local to this hub, like the bot's sign-in.
"""
import os
import re
import sys
import uuid
from urllib.parse import urlsplit

from core import catalog, engines, net, redact

NAMES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


def scrub(text):
    """An engine can repeat a proxy URL in a refusal. Strip the whole authority before truncating
    the error for a log, the page or a journal fact. Never apply this to commands awaiting approval."""
    if not isinstance(text, str) or "@" not in text:
        return text
    return re.sub(r"""(?i)https?://[^\s/@]+@[^\s/'"<>]+""", redact.MASK, text)


_REFERENCE = re.compile(r"(?:\$\{?|%)((?:https?|all)_proxy)\b", re.I)


def exposes(name, server, env):
    """MCP environment values can carry a login. The command line, URL and headers cannot.
    Plugin references may already be expanded. Project and catalog references are still literal."""
    if not isinstance(server, dict):
        return False
    secrets = {k.lower(): v for k, v in env.items() if k.lower() in NAMES[:-1] and isinstance(v, str) and "@" in v}
    if secrets:
        for field in ("command", "args", "url", "headers"):
            text = str(server.get(field, ""))
            if any(v in text for v in secrets.values()) or any(k.lower() in secrets for k in _REFERENCE.findall(text)):
                print(f"catalog: MCP server {scrub(name)} skipped: {field} would expose proxy credentials. "
                      "Pass the proxy through env.", file=sys.stderr)
                return True
    return False


def path():
    return os.path.join(catalog.config_dir(), "proxy.json")


def _address(value):
    """HTTP(S) authority only. Escape delimiters in credentials, including @. Never echo a parser error."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or not re.fullmatch(
            r"https?://(?:[a-zA-Z0-9._~%+-]+(?::[a-zA-Z0-9._~%+:-]*)?@)?"
            r"(?:[a-zA-Z0-9._-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]{1,5})?/?", value):
        return False
    try:
        u = urlsplit(value)
        return bool(u.hostname and u.port != 0 and not re.search(r"%(?![0-9a-fA-F]{2})", value))
    except ValueError:
        return False


def _route(row):
    if not isinstance(row, dict):
        return None
    if row.get("mode") == "direct":
        return {"mode": "direct"}
    bypass = row.get("no_proxy", "")
    if row.get("mode") == "custom" and _address(row.get("url")) and isinstance(bypass, str) and \
            re.fullmatch(r"[a-zA-Z0-9.:_*,\[\]/ -]{0,2048}", bypass):
        return {"mode": "custom", "url": row["url"], "no_proxy": bypass}
    return None


def _read():
    try:
        raw = catalog.read_settings(path())
    except (OSError, ValueError, RecursionError):
        return None
    return raw if isinstance(raw, dict) and isinstance(raw.get("engines", {}), dict) else None


def _choice(raw, engine):
    if engine and (own := _route(raw.get("engines", {}).get(engine))):
        return own
    return _route(raw.get("hub"))


def variables(engine=None):
    """Both spellings agree. An explicit direct route must also defeat the OS fallback of urllib and
    settings read later by Claude Code. Overlays (Claude settings, a tmux pane) need the empty strings."""
    route = _choice(_read() or {}, engine)
    if not route:
        return {}
    url = route.get("url", "")
    bypass = net.no_proxy({"no_proxy": route["no_proxy"]}) if url else "*"
    return {key: bypass if name == "no_proxy" else url
            for name in NAMES for key in (name, name.upper())}


def merge(env, replace):
    """Remove all spellings before inserting the new ones, even on a case-sensitive platform."""
    if not replace:
        return dict(env)
    return {**{k: v for k, v in env.items() if k.lower() not in NAMES}, **replace}


def apply(env, engine=None):
    """A fresh environment, after user settings, modules and account variables. No process-wide mutation."""
    return merge(env, {k: v for k, v in variables(engine).items() if v})


def _rev(raw):
    rev = raw.get("rev")
    return rev if isinstance(rev, str) and re.fullmatch("[0-9a-f]{32}", rev) else ""


def _legacy_source():
    """Explain where the session launch variables came from, even on a hub with no explicit choice."""
    user = catalog.user_env()
    supplied = {k for k, v in user.items() if k.lower() in NAMES[:-1] and v}
    other = any(k.lower() in NAMES[:-1] and v and k not in user for k, v in os.environ.items())
    if supplied:
        return "both" if other else "claude"
    return "environment"


def view(cfg, values):
    """GET /api/engines. Only names, never the URL, bypass list or a hash of either."""
    raw = _read()
    if raw is None:
        return {"broken": True}
    hub = _route(raw.get("hub"))
    mode = hub["mode"] if hub else "auto"
    legacy = "hub" if hub else _legacy_source()
    rows = {}
    for engine in engines.ENGINES:
        own = _route(raw.get("engines", {}).get(engine))
        rows[engine] = {"mode": own["mode"], "source": "own"} if own else {"mode": "inherit", "source": legacy}
    bot = cfg.get("telegram")
    return {"rev": _rev(raw), "values": values, "hub": {"mode": mode}, "engines": rows,
            "telegram": not hub and isinstance(bot, dict) and bot.get("proxy") is True}


class Conflict(Exception):
    """An old form would replace a choice (possibly a password) made in another tab."""


def save(body):
    """Replace one row as a whole. Auto and inherit drop the old secret. No read/modify/write outside the lock."""
    engine, mode = body.get("engine"), body.get("mode")
    if "engine" in body and (not isinstance(engine, str) or engine not in engines.ENGINES):
        raise ValueError
    route = _route(body)
    if not route and mode != ("inherit" if engine else "auto"):
        raise ValueError
    if mode != "custom" and ("url" in body or "no_proxy" in body):
        raise ValueError
    with catalog.edit_settings(path(), private=True) as raw:
        if not isinstance(raw, dict) or not isinstance(raw.get("engines", {}), dict):
            raise ValueError
        if body.get("rev") != _rev(raw):
            raise Conflict
        rows = raw.setdefault("engines", {}) if engine else raw
        key = engine or "hub"
        if route:
            rows[key] = route
        else:
            rows.pop(key, None)
        raw["rev"] = uuid.uuid4().hex
