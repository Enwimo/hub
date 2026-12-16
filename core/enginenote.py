"""The core's note after an engine switch (spec of two engines §4.3): the first thing a process of the new engine reads
(reducer._engine_note makes the message when that process comes up; this module writes its text and keeps the results
it tells).

What it carries — all of it already in the core's state, nothing read from the journal:
- which conversation this is: the session's earlier one on that engine (it lacks what came since) or a new one;
- what the session is about, its open task, its open cards to the owner and what it said it waits for (hub waiting);
- its recent talk, oldest first: the messages delivered to it, each with who wrote it and its number (hub show mN gives
  it whole), and its own turn results (log_result keeps the last LOG: the last one long, the earlier ones by their head).
  Going back to its earlier conversation, only what came since the earlier switch; a message older than the kept results
  is left out (its answer is not there, it would look unanswered). A message still in its queue is not in it: the queue
  comes after the note anyway; nor is an earlier note. Long items keep their start and end; the newest that fit TALK
  characters go in;
- how to find what is older or left out: hub show <name> --grep, hub show mN, hub show <name> -n 40 --full — the journal
  and its archives, both engines.
Every piece of text goes through redact.mask before it is cut: a key the session was given does not go on to the other
provider in the note, also when a cut splits it.

The note message carries AT (the switch's time): its place first in the queue (reducer.queue_key, as an urgent line's,
without an urgent line's other effects), through a restart hold (core/restart.lets_through), and the start of the talk
the next note tells going back.
"""
from core import delegations, engines, owner, redact
from core.coretext import T

TALK = 12000       # characters of the talk the note carries (the newest that fit)
ITEM = 2000        # characters of one message or result: its start and its end, cut in the middle
LOG = 5            # results of the last turns on an engine kept for the note
LOG_TEXT = 300     # characters of each kept result but the last (its head)
CUT = " […] "
AT = "engine_at"   # the field of the note message: the switch's time


def clip(text, n=ITEM):
    """The text, or its start and its end with CUT between when it is longer than n."""
    text = str(text or "").strip()
    if len(text) <= n:
        return text
    head = n * 7 // 10
    return text[:head].rstrip() + CUT + text[-(n - head - len(CUT)):].lstrip()


def _said(text, n=ITEM):
    """A piece of text for the note: masked, then cut, on one line."""
    return " ".join(clip(redact.mask(str(text or "")), n).split())


def log_result(sess, seq, ts, text):
    """A turn result on the engine the session is on, for the note of the next switch: the last LOG, the newest one
    long and masked; the time of the last one dropped (engine_log_from) — a message delivered before it is older than
    the kept results."""
    log = [{**r, "text": redact.mask(r["text"])[:LOG_TEXT]} for r in sess.get("engine_log") or []]   # a core before
    # this one kept them unmasked: masked before the cut too
    log.append({"seq": seq, "ts": ts, "text": clip(redact.mask(text))})
    if len(log) > LOG:
        sess["engine_log_from"] = log[-LOG - 1].get("ts") or 0
    sess["engine_log"] = log[-LOG:]


def _delivered(m):
    """When a delivered message came to the session (its last move), else when it was made."""
    return m.get("since") or m["created"]


def _told(m, name, since, skip):
    """A message of the talk: delivered to the session after since, words (not a built-in command), not a note."""
    return m["session"] == name and m["state"] == "delivered" and _delivered(m) > since \
        and isinstance(m.get("text"), str) and not m.get("command") and not m.get("builtin") and AT not in m \
        and m["id"] not in skip


def talk(st, sess, since, log, skip=()):
    """[line] of the talk delivered after `since`, oldest first: messages to the session (not built-in commands, not a
    note — AT, or in skip: one of a core before the mark) and the results of log, the newest that fit TALK. A result
    kept by a core before the time field goes after the messages."""
    items = [(_delivered(m), f"- {m['id']}{m.get('origin') or ''}: " + _said(m["text"]))
             for m in st["messages"].values() if _told(m, sess["name"], since, skip)]
    items +=[(row.get("ts") or float("inf"), T("core.enginenote.you", "- you: ") + _said(row["text"]))
              for row in log]
    items.sort(key=lambda x: x[0])
    kept, size = [], 0
    for _, line in reversed(items):
        size += len(line) + 1
        if size > TALK:
            break
        kept.append(line)
    return kept[::-1]


def place(queued, ts):
    """(created, extra fields) of the note: before what waited in the queue while the old engine's turn ran (older
    first), and AT — its place before an urgent line too (reducer.queue_key; a live switch: a "go on" sent with --now
    while the new process came up was read first, and the note came mid-turn)."""
    first = min((m["created"] for m in queued), default=ts)
    return min(first - 0.001, ts), {AT: ts}


def _waits(sess, ts):
    """Its open cards to the owner (owner.open_asks: asked, not answered, not expired) and what it said it waits for
    (hub waiting; one written to since is stale)."""
    out = ""
    cards = owner.open_asks(sess, ts)
    if cards:
        out += T("core.enginenote.cards", "\nYour open cards to the owner (the answer comes to you as a message):")
        for ask in cards:
            out += f"\n- {ask['id']} — " + _said(owner.question_text(ask), 300)
    wait = sess.get("waiting") or {}
    if wait.get("text") and "stale" not in wait:
        out += T("core.enginenote.waits", "\nYou said you wait for: {what}.").format(what=_said(wait["text"], 300))
    return out


def text(st, sess, was, to, back, log, ts, prev=None, log_from=None):
    """The note's text. was/to — the engines; back — its earlier conversation on `to`; log, log_from — what log_result
    kept on the engine it leaves (taken off the session at the switch); prev — the earlier switch's note, if the state
    still has it: the talk starts at that switch — going back, what came before it is in the conversation it returns
    to, and in a new one its answers are gone (the log is taken at every switch)."""
    old, new, name = engines.label(was), engines.label(to), sess["name"]
    prev = prev if prev and prev.get("session") == name else None
    since = max((prev.get(AT) or prev["created"]) if prev else 0, log_from or 0)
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
    lines = talk(st, sess, since, log, (prev["id"],) if prev else ())
    if lines:
        out += T("core.enginenote.talk", "\nYour recent talk, oldest first (long items are cut in the middle):")
        out += "".join("\n" + line for line in lines)
    out += T("core.enginenote.search", "\nWhat is older or cut: hub show {name} --grep \"<words>\" (both engines, the "
                                       "archives too), one message whole: hub show mN, your steps with their commands: "
                                       "hub show {name} -n 40 --full. Go on with what you were doing.").format(name=name)
    return out
