"""The core's note after an engine switch (spec of two engines §4.3): the first thing a process of the new engine reads
(reducer._engine_note makes the message when that process comes up; this module writes its text).

What it carries — all of it already in the core's state, nothing read from the journal:
- which conversation this is: the session's earlier one on that engine (it lacks what came since) or a new one;
- what the session is about, its open task, its open cards to the owner and what it said it waits for (hub waiting);
- the talk since it came to the engine it leaves, oldest first: the messages delivered to it, each with who wrote it and
  its number (hub show mN gives it whole), and its own turn results (reducer._engine_log keeps them: the last one long,
  the earlier ones by their head). A message still in its queue is not in it: the queue comes after the note anyway.
  Long items keep their start and end; the newest that fit TALK characters go in;
- how to find what is older or left out: hub show <name> --grep, hub show mN, hub show <name> -n 40 --full — the journal
  and its archives, both engines.
Each item goes through redact.mask: a key the session was given does not go on to the other provider in the note.
"""
from core import delegations, engines, owner, redact
from core.coretext import T

TALK = 12000       # characters of the talk the note carries (the newest that fit)
ITEM = 2000        # characters of one message or result: its start and its end, cut in the middle
CUT = " […] "


def clip(text, n=ITEM):
    """The text, or its start and its end with CUT between when it is longer than n."""
    text = str(text or "").strip()
    if len(text) <= n:
        return text
    head = n * 7 // 10
    return text[:head].rstrip() + CUT + text[-(n - head - len(CUT)):].lstrip()


def _one_line(text):
    return " ".join(str(text or "").split())


def talk(st, sess, since, log, skip=()):
    """[(ts, line)] of the talk since `since`, oldest first: delivered messages to the session (not built-in commands,
    not the ones in skip) and the results of log, the newest that fit TALK."""
    items = [(m.get("since") or m["created"], f"- {m['id']}{m.get('origin') or ''}: "
              + _one_line(redact.mask(clip(m["text"]))))
             for m in st["messages"].values()
             if m["session"] == sess["name"] and m["state"] == "delivered" and m["created"] > since
             and isinstance(m.get("text"), str) and not m.get("command") and not m.get("builtin")
             and m["id"] not in skip]
    items += [(row.get("ts") or 0, T("core.enginenote.you", "- you: ") + _one_line(redact.mask(row["text"])))
              for row in log]
    items.sort(key=lambda x: x[0])
    kept, size = [], 0
    for item in reversed(items):
        size += len(item[1]) + 1
        if size > TALK:
            break
        kept.append(item)
    return kept[::-1]


def place(queued, ts):
    """(created, extra fields) of the note: first in the session's queue (reducer.queue_key: urgent first, then older) —
    before what waited while the old engine's turn ran, and before an urgent line too (a live switch: a "go on" sent
    with --now while the new process came up went first, and the note came mid-turn, after it was read)."""
    first = min((m["created"] for m in queued), default=ts)
    return min(first - 0.001, ts), ({"urgent": True} if any(m.get("urgent") for m in queued) else {})


def _waits(sess, ts):
    """Its open cards to the owner (owner.open_asks: asked, not answered, not expired) and what it said it waits for
    (hub waiting; one written to since is stale)."""
    out = ""
    cards = owner.open_asks(sess, ts)
    if cards:
        out += T("core.enginenote.cards", "\nYour open cards to the owner (the answer comes to you as a message):")
        for ask in cards:
            out += f"\n- {ask['id']} — " + _one_line(redact.mask(clip(owner.question_text(ask), 300)))
    wait = sess.get("waiting") or {}
    if wait.get("text") and "stale" not in wait:
        out += T("core.enginenote.waits", "\nYou said you wait for: {what}.").format(what=_one_line(wait["text"]))
    return out


def text(st, sess, was, to, back, log, ts, prev=None):
    """The note's text. was/to — the engines; back — its earlier conversation on `to`; log — reducer._engine_log's rows
    of the engine it leaves; prev — the earlier switch's note, if the state still has it: going back, the talk before it
    is in the conversation it returns to, and the note itself is not its talk."""
    old, new, name = engines.label(was), engines.label(to), sess["name"]
    prev = prev if prev and prev.get("session") == name else None
    since = prev["created"] if back and prev else 0
    skip = (prev["id"],) if prev else ()
    out = T("core.reducer.engine_note_head", "Your engine changed: {old} -> {new}. ").format(old=old, new=new)
    out += (T("core.reducer.engine_note_back", "This is your earlier conversation on {new}; it does not have what you did "
                                               "on {old} since.") if back else
            T("core.reducer.engine_note_new", "This is a new conversation on {new}: what you did on {old} is not in "
                                              "it.")).format(old=old, new=new)
    if sess.get("about"):
        out += T("core.reducer.engine_note_about", " You are: {about}.").format(about=sess["about"])
    did, _ = delegations.open_task(st, name)
    if did:
        out += T("core.reducer.engine_note_task", " Your open task: {id} (hub task show {id}).").format(id=did)
    out += _waits(sess, ts)
    lines = talk(st, sess, since, log, skip)
    if lines:
        out += T("core.enginenote.talk", "\nThe talk on {old} since you came to it, oldest first (long items are cut in "
                                         "the middle):").format(old=old)
        out += "".join("\n" + line for _, line in lines)
    out += T("core.enginenote.search", "\nWhat is older or cut: hub show {name} --grep \"<words>\" (both engines, the "
                                       "archives too), one message whole: hub show mN, your steps with their commands: "
                                       "hub show {name} -n 40 --full. Go on with what you were doing.").format(name=name)
    return out
