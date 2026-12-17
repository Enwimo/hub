"""Fill missing native spawn arguments from the calling Codex thread, when its local index is available."""
import contextlib
import math
import os
from pathlib import Path
import re
import sqlite3


def parent_pair(state, hook):
    """Pool accounts share this sqlite_home. Never fall back to an older index or to the root of a nested call."""
    home = Path(state) / "codex-home"
    indexes = ((int(m[1]), path) for path in home.glob("state_*.sqlite")
               if (m := re.fullmatch(r"state_(\d+)\.sqlite", path.name)))
    _, index = max(indexes, default=(0, None))
    parent = hook.get("agent_id", hook.get("session_id"))
    if not index or not isinstance(parent, str) or not parent:
        return None
    with contextlib.closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        row = db.execute("SELECT model, reasoning_effort FROM threads WHERE id = ?", (parent,)).fetchone()
    if row and all(isinstance(value, str) and value.strip() for value in row):
        return row
    return None


def supports(state, model, effort):
    """Only a current local model/list can confirm the level. Never start a catalog refresh in the hook."""
    from core import engines, modellist
    models, ts = modellist.read(state, engines.CODEX)
    if not models or not math.isfinite(ts) or modellist.stale(state, engines.CODEX, ts):
        return False
    return any(m["id"] == model and effort in m["efforts"] for m in models)


def inherit(hook, tool, args):
    """Leave forks, existing branches, complete pairs and unverifiable calls to Codex."""
    name = tool.lower().removeprefix("functions.").removeprefix("collaboration").lstrip("._:")
    if name not in ("spawn_agent", "agent") or not isinstance(args, dict) or args.get("fork_turns") == "all":
        return None
    model = args.get("model")
    if model is not None and args.get("reasoning_effort") is not None:
        return None
    try:
        state = os.environ["HUB_STATE_DIR"]
        pair = parent_pair(state, hook)
        if not pair or model is not None and not supports(state, model, pair[1]):
            return None
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return None
    updated = dict(args)
    if model is None:
        updated["model"] = pair[0]
    if args.get("reasoning_effort") is None:
        updated["reasoning_effort"] = pair[1]
    return updated
