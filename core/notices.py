"""Delivery of core notices. Only the producer of a notice can identify its request.

The hub used to queue each status as a separate turn. Never reinterpret that part of
the journal as mid-turn delivery: an old core did not type those messages.
"""
from core import chain, forms
from core.machines import ENDED


def status(d):
    """A copy of a task status, never the reply sent to the person or session waiting."""
    return {"kind": "delegation.status", "id": d["id"], "state": d["state"]}


def enabled(st):
    """An old binary can retain unknown snapshot fields across a rollback."""
    return bool(st.get("started_seq") and st.get("inbox_delivery_seq") == st["started_seq"])


def started(st, data):
    if data.get("inbox_delivery") != 1:
        st.pop("inbox_delivery_seq", None)
        return
    st["inbox_delivery_seq"] = st["started_seq"]
    for msg in st["messages"].values():
        if msg["state"] in ("queued", "typing") and not msg.get("notice") and forms.is_core(msg):
            notice = _legacy(st, msg)
            if notice:
                msg["notice"] = notice


def _legacy(st, msg):
    """Old snapshots have the core's structured phrase id and arguments, but no turn of
    the requester. Recover only what they say. Never match words or guess a turn."""
    for start, _, key, args in msg.get("l10n") or ():
        if start or not isinstance(args, dict):
            continue
        if key == "core.msg.handoff_slept" and args.get("name"):
            return closed_handoff(st, args["name"])
        if key == "core.delegations.close_it" and args.get("id") == msg.get("task") and msg.get("task"):
            return {"kind": "delegation.close", "id": msg["task"]}
        if key == "core.msg.connected":
            for _, _, part, fields in msg["l10n"]:
                if part == "core.msg.connected_task" and isinstance(fields, dict):
                    msg.update(connected_task(st, msg["session"], fields.get("did"), msg["created"]))
                    break
        if key == "core.msg.run_failed" and args.get("name"):
            return {"kind": "task.run_failed", "name": args["name"], "parent": msg.get("for_delegation")}
        if key == "core.msg.run_queued" and args.get("name"):
            return {"kind": "task.run_queued", "name": args["name"]}
        if key in ("core.tools.approved", "core.tools.approved_had", "core.tools.approved_asleep"):
            return {"kind": "tools.approved"}
        if key == "core.tools.asks" and args.get("name") and args.get("tool"):
            return {"kind": "tools.requested", "name": args["name"], "tool": args["tool"]}
        if key in ("core.mcpwatch.auth", "core.mcpwatch.auth_confirm") and args.get("server"):
            return {"kind": "mcp.auth", "server": args["server"]}
        if key == "core.mcpwatch.down_hub" and args.get("server"):
            return {"kind": "mcp.down", "server": args["server"]}
        state = {"core.delegations.passed": "working", "core.delegations.replied": "replied",
                 "core.delegations.replied_more": "replied", "core.delegations.stopped_hub": "stopped",
                 "core.delegations.stopped_session": "stopped"}.get(key)
        if state and args.get("id"):
            return {"kind": "delegation.status", "id": args["id"], "state": state}
    return None


def connected_task(st, name, did, ts):
    """The tool restart explicitly continues this task. While a child is working the
    parent never left 'working', so continued() did not replace its original marker."""
    d = st["delegations"].get(did) or {}
    first = st["messages"].get(d.get("message")) or {}
    # An assignment still in the queue will have its own turn, even if the
    # restart named it. On upgrade it may have been read since the restart.
    if enabled(st) and d.get("session") == name and d.get("state") == "working" \
            and first.get("session") == name and first.get("state") == "delivered" \
            and first.get("delivered_at") is not None and first["delivered_at"] <= ts:
        return {"for_delegation": did}
    return {}


def closed_handoff(st, name):
    """Only the coordinator's sleep receipt for an executor whose tasks are all closed.
    Its actual reports to the setter, and handovers of other sessions, are separate."""
    if enabled(st) and (st["sessions"].get(name) or {}).get("role") == "executor":
        tasks = [d for d in st["delegations"].values() if d["session"] == name]
        if tasks and all(d["state"] in ENDED for d in tasks):
            return {"kind": "handoff.closed", "name": name}
    return None


def requester(st, sess):
    """The actual turn at request time, including turns without an owner message."""
    if enabled(st) and sess.get("state") in chain.BUSY and sess.get("turn_seq"):
        return {"requested_in": sess["turn_seq"]}
    return {}


def superseded(st, msg):
    """A fact that removes a decision from the queue. A retry alone proves nothing."""
    note = msg["notice"]
    kind, name = note["kind"], note.get("name")
    if kind == "handoff.closed":
        return True
    if kind == "delegation.close":
        return (st["delegations"].get(note["id"]) or {}).get("state") != "replied"
    if kind == "tools.approved":
        return True   # the grant itself is in the recipient's history
    if kind == "delegation.status":
        d = st["delegations"].get(note["id"])
        if not d or note["state"] == "replied" and not d.get("for"):
            return False   # without an owner reply this may be the only copy of the result
        return d["state"] != note["state"]
    if kind == "mcp.auth":
        return "mcp_waits" in st and not st["mcp_waits"].get(note["server"])
    if kind == "mcp.down":
        from core import mcpwatch
        server = note["server"]
        return "mcp_down_told" in st and server not in st["mcp_down_told"] and not mcpwatch.failed_at(st, server)
    if kind == "task.run_queued":
        run = (st.get("runs") or {}).get(name)
        return not run or run.get("state") != "queued" or run.get("ts") != msg["created"]
    if kind == "tools.requested":
        sess = st["sessions"].get(name) or {}
        from core import tools
        tool = tools.resolve(st, sess, note["tool"])
        return not any(r["state"] == "requested" and r["since"] == msg["created"]
                       and tools.resolve(st, sess, r["tool"]) == tool for r in sess.get("requests") or ())
    if kind != "task.run_failed":
        return False   # outcomes of different commands never supersede one another
    parent, root = note.get("parent"), note.get("root")
    if parent and (st["delegations"].get(parent) or {}).get("state") in ENDED:
        return True
    who = msg["to"]
    target = st["sessions"].get(name) or {}
    if target.get("raised_by") == who and target.get("role") == "executor":
        return any(d["session"] == name and d.get("for_session") == who and d.get("by") == who
                   and d["created"] >= msg["created"] and (not parent or d.get("parent") == parent)
                   and (not root or d.get("root") == root) for d in st["delegations"].values())
    return False


def active_task(st, sess, did):
    """A repeat turn may be answering a task which already has its first reply."""
    task = st["delegations"].get(did) or {}
    return (did == sess.get("delegation") and task.get("session") == sess["name"]
            and task.get("state") in ("working", "replied", "stopped", "spec"))


def in_turn(st, sess, msg):
    """Only to the session doing the work that requested this action. Never forward a
    mid-turn insertion to a raiser, a different assignment or a pre-restart process."""
    note = msg["notice"]
    turn = sess.get("turn_seq") or 0
    if msg["to"] != sess["name"] or turn <= st.get("started_seq", 0) or not forms.is_core(msg):
        return False
    if note["kind"] == "delegation.status":
        d = st["delegations"].get(note["id"]) or {}
        if note["state"] != "stopped" or d.get("state") != "stopped" or d.get("by") != sess["name"] \
                or d.get("for_session") != sess["name"]:
            return False
        if d.get("parent"):
            return d["parent"] == sess.get("delegation")
        return not sess.get("delegation") and bool(d.get("root") and d["root"] == sess.get("turn_root"))
    if note["kind"] != "task.run_failed" or note.get("turn") != turn:
        return False
    if note.get("parent"):
        return active_task(st, sess, note["parent"])
    return not sess.get("delegation") and (not msg.get("root") or msg["root"] == sess.get("turn_root"))


def timed(st, sess, msg):
    """At the ordinary inbox deadline, only known, still actionable service messages.
    A continuation for another task must start its own turn."""
    note = msg.get("notice") or {}
    if msg["to"] != sess["name"] or not note:
        return False
    if note["kind"] == "task.run_failed":
        return in_turn(st, sess, msg)
    if note["kind"] == "delegation.status":
        d = st["delegations"].get(note["id"]) or {}
        if d.get("parent") and d["parent"] != sess.get("delegation"):
            return False
        return d.get("state") == note["state"] and note["state"] in ("replied", "stopped")
    return note["kind"] in ("mcp.auth", "mcp.down", "tools.requested", "task.run_queued")
