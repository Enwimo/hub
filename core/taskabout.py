"""Resolve a session's --about before accepting its letter and keep the reply on that task."""
from core import executors
from core.coretext import T
from core.tools import Rejected

SEND_ABOUT = T("core.reducer.send_about",
               "That number does not match a task you can continue with {name}. Try hub send {name} --about <{ids}> \"<text>\"")


def started(st, version):
    """A rollback can leave newer fields in a snapshot, but updates started_seq on every start."""
    if isinstance(version, int) and version >= 2:
        st["task_about"] = {"version": version, "start": st["started_seq"]}
    else:
        st.pop("task_about", None)


def _enabled(st):
    rule = st.get("task_about") or {}
    return rule.get("version", 0) >= 2 and rule["start"] == st.get("started_seq")


def _mine(task, name, sender):
    """A raiser can continue a task it set (including --for mN) or one reporting to it."""
    return task and task["session"] == name and task["state"] != "done" \
        and sender in (task.get("for_session"), task.get("by"))


def _find(st, name, about, sender):
    """One owner message can name several tasks. Prefer the addressee's own for a checked send.
    Keep the first match for forwarding via the parent, wakes and old journals."""
    if not name or not about:
        return None
    first = None
    for d in st["delegations"].values():
        if d["state"] == "done" or about not in (d["id"], d.get("for"), d.get("message")):
            continue
        if not sender or _mine(d, name, sender) or about == d["id"]:
            return d
        first = first or d
    return first


def _refuse(st, name, sender):
    from core import delegations, reducer
    mine = sorted((d for d in st["delegations"].values() if _mine(d, name, sender)), key=delegations.born)
    if mine:
        raise Rejected(SEND_ABOUT.format(name=name, ids="|".join(d["id"] for d in mine[-3:])))
    closed = reducer.reworkable(st, name, sender)
    raise Rejected(reducer.WAKE_REWORK.format(name=name, ids="|".join(closed[-3:])) if closed
                   else reducer.WAKE_NO_TASK.format(name=name))


def _address(st, task, name):
    """An addition sent via the parent follows the task to its live executor."""
    holder = st["sessions"].get(task["session"]) or {}
    if task["session"] != name and holder.get("raised_by") == name \
            and holder.get("state") not in ("removed", "closed", "failed") and not executors.dormant(holder):
        return task["session"]
    return name


def route(st, data, name, origin):
    """Return the final address, origin and message fields. Only a raiser's numbered send gets
    checked_about. A wake has already taken its own path through the wake checks and _wake_task."""
    sender = data.get("sender") if "about" in data and data.get("channel") == "session" \
        and not data.get("wake") and _enabled(st) else None
    task = _find(st, name, str(data.get("about") or "").strip(), sender)
    fields = {"about": data["about_task"]} if data.get("about_task") else {}
    if task:
        fields["about"] = task["id"]
        name = _address(st, task, name)
        origin += f", an addition to task {task['id']}"
    target = st["sessions"].get(name) or {}
    if sender and target.get("role") == "executor" and target.get("raised_by") == sender:
        if not _mine(task, name, sender):
            _refuse(st, name, sender)
        fields["checked_about"] = True
    return name, origin, fields


def answers(st, read, asked):
    """Check each letter before taking the first answer from its sender. A plain answer
    can ride with a letter about another task, even from the same sender."""
    from core import delegations
    for msg in read:
        who = delegations._letter_from(msg)
        if who not in asked:
            continue
        if msg.get("checked_about") and _enabled(st) and asked[who]["task"] != msg["about"]:
            continue
        yield who


def followup(st, sess, msg, fresh, default):
    """A named letter can start a turn on a working task, even without a hold or with a
    question still open. An insertion into an ongoing task stays with that turn."""
    if not fresh and sess.get("delegation"):
        return
    if not msg.get("checked_about") or not _enabled(st):
        if not sess.get("delegation"):
            default(st, sess, msg)
        return
    d = st["delegations"].get(msg["about"])
    if not _mine(d, sess["name"], msg.get("sender")) or d["created"] > msg["created"]:
        return
    if sess.get("delegation") == d["id"] and not sess.get("also_tasks"):
        return   # already on this task, do not pin it to the next unmarked turn
    _attach(sess, d["id"])


def _attach(sess, task):
    # After an empty result, keep any other work for the next turn. Pinning this
    # reply in last_task would take the following unmarked turn away from it too.
    held = sess.pop("service_held", [])
    if isinstance(held, str):
        held = [held]   # older snapshots held one ID
    carried = [*held, sess.get("delegation"), *sess.pop("also_tasks", [])]
    pending = [did for did in dict.fromkeys(carried) if did and did != task]
    if pending:
        sess["service_held"] = pending
    sess["last_task"] = None if pending else task
    sess["delegation"] = task
