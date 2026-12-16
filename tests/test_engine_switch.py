"""An engine switch of a live session (spec of two engines §4.3, slice 7): the owner or the hub picks a model of the
other engine — the session goes on in its own conversation on that engine. The switch is marked at once (the timeline's
row); the core's note is made when a process of the new engine comes up (host.done spawn names its engine) and goes
first in the queue: which conversation this is, what it is about, its open task, its last results on the other engine
(the turn still running on it included), the whole record. A sleeping session is not woken by a switch; the session
itself does not change its engine."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import unittest

from core import reducer, views

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Base(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", about="tiles for the map", **OWN)
        self.up("claude")
        self.assertNotIn("engines_seen", self.sess())   # no turn yet: no conversation on any engine

    def ev(self, type, entity=None, **data):
        self.seq += 1
        e = {"seq": self.seq, "ts": 100 + self.seq, "type": type, "entity": entity, "data": data}
        self.st, self.acts, why = reducer.reduce(self.st, e)
        self.last = e
        return why

    def sess(self):
        return self.st["sessions"]["maps"]

    def up(self, engine, name="maps"):
        """The daemon raised a process of the engine (host.done spawn names it), and it came up."""
        self.ev("host.done", name, do="spawn", result="spawned", engine=engine)
        self.ev("session.started", name)

    def send(self, text="go on"):
        self.ev("message.received", None, to="maps", text=text, channel="web", owner=True)
        return max((m for m in self.st["messages"].values() if m["session"] == "maps" and m.get("from_owner")),
                   key=lambda m: m["created"])["id"]

    def turn(self, text, started=True):
        mid = self.send()
        if started:
            self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.result", "maps", text=text)
        self.ev("turn.stopped", "maps")

    def note(self):
        return self.st["messages"].get(self.sess().get("engine_note") or "")

class Switch(Base):
    def test_to_codex_and_back(self):
        self.turn("cached the tiles of zoom 3")
        self.turn("fixed the seam at 180 degrees")
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        rows = views._items(self.st, self.last)
        self.assertEqual([(n, r["code"]) for n, r in rows], [("maps", "engine")])
        self.assertIn("Codex", rows[0][1]["text"])
        self.assertIsNone(self.note())   # made when a Codex process comes up
        self.up("codex")
        note = self.note()
        self.assertEqual((note["state"], note["session"]), ("typing", "maps"))   # the first thing typed to it
        for part in ("Claude Code -> Codex", "a new conversation on Codex", "tiles for the map",
                     "cached the tiles of zoom 3", "fixed the seam", "hub show maps"):
            self.assertIn(part, note["text"])
        self.assertNotIn("engine_log", self.sess())
        self.ev("turn.started", "maps", marker=note["id"])   # its turn on the note: not one of its results
        self.ev("turn.result", "maps", text="noted, going on")
        self.ev("turn.stopped", "maps")
        self.turn("the cache is on the disk now")
        self.assertEqual(self.sess()["engines_seen"], ["claude", "codex"])
        self.assertEqual([r["text"] for r in self.sess()["engine_log"]], ["the cache is on the disk now"])
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        back = self.note()
        self.assertIn("your earlier conversation on Claude Code", back["text"])
        self.assertIn("the cache is on the disk now", back["text"])
        self.assertNotIn("zoom 3", back["text"])

    def test_the_note_goes_first_and_a_running_turn_gets_into_it(self):
        mid = self.send("long job")
        self.ev("turn.started", "maps", marker=mid)   # busy on Claude Code
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        waiting = self.send("and then this")   # waits for the turn's end
        self.ev("turn.result", "maps", text="migrated the store, tests green")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        note = self.note()
        self.assertIn("migrated the store", note["text"])
        queued = sorted((m for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] in
                         ("queued", "typing")), key=reducer.queue_key)
        self.assertEqual([m["id"] for m in queued][:2], [note["id"], waiting])

    def test_a_sleeping_session_is_not_woken_by_a_switch(self):
        self.ev("session.ended", "maps", reason="logout")   # closed by a human: asleep
        self.assertIn(self.sess()["state"], ("parked", "asleep"))
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.assertIn(self.sess()["state"], ("parked", "asleep"))
        self.assertFalse([a for a in self.acts if a.get("do") == "spawn"])
        self.assertIsNone(self.note())

    def test_back_before_a_process_came_up_tells_nothing(self):
        self.turn("cached the tiles")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.ev("session.model_set", "maps", model="sonnet", **OWN)
        self.assertNotIn("engine_switch", self.sess())
        self.assertEqual(len(self.sess()["engine_log"]), 1)   # its log stays for a real switch later
        self.assertEqual([r["text"] for _, r in views._items(self.st, self.last)], ["goes on on Claude Code — its own "
                                                                                    "conversation there"])
        self.up("claude")
        self.assertIsNone(self.note())

    def test_a_new_conversation_forgets_the_other_engines(self):
        self.turn("cached the tiles")
        self.ev("session.started", "maps", session_id="s-new")   # /clear
        self.assertEqual(self.sess()["engines_seen"], [])
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.up("codex")
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("a new conversation on Claude Code", self.note()["text"])

    def test_an_engine_a_process_only_came_up_on_is_not_a_conversation(self):
        # up on Claude Code with no turn, moved to Codex and worked there, back: Claude Code starts afresh
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.up("codex")
        self.turn("cached the tiles", started=False)
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("a new conversation on Claude Code", self.note()["text"])

    def test_a_session_moved_before_its_first_turn_gets_no_note(self):
        # the hub raised an agent and gave it a Codex model a moment later: up on Claude Code with no turn there. The
        # note's "go on with what you were doing" sent the new session reading an empty record for minutes
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", channel="session", owner=False, sender="hub")
        self.assertEqual(self.sess()["engine_switch"], {"from": "claude", "to": "codex"})
        task = self.send("tile the north")
        self.up("codex")
        self.assertIsNone(self.note())
        self.assertNotIn("engine_switch", self.sess())
        typed = [m["id"] for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] == "typing"]
        self.assertEqual(typed, [task])   # the first thing it reads is its task
        self.turn("tiled the north")   # it works there, and a later move tells of it as before
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("tiled the north", self.note()["text"])

    def test_a_task_typed_before_the_move_is_not_lost(self):
        # the other order: the hub raised it with its task (typed to Claude Code), then gave it a Codex model. The
        # relaunch waits for that turn to start; the turn is a conversation there, so Codex gets the note with it. A
        # guard (green before the change too): the no-turn check must not take this order for a session with no work
        task = self.send("tile the north")
        self.assertEqual(self.st["messages"][task]["state"], "typing")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", channel="session", owner=False, sender="hub")
        self.assertNotIn("release", [a.get("do") for a in self.acts])   # the typed line holds the relaunch
        self.ev("turn.started", "maps", marker=task)
        self.ev("turn.result", "maps", text="started on the north tiles")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        note = self.note()
        self.assertIsNotNone(note)
        self.assertIn("started on the north tiles", note["text"])

    def test_a_revived_session_keeps_its_conversations(self):
        self.turn("cached the tiles")
        self.ev("session.ended", "maps", reason="logout")
        self.ev("session.remove_requested", "maps", **OWN)
        self.assertEqual(self.sess()["state"], "removed")
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", revive=True, **OWN)
        self.assertEqual(self.sess()["engines_seen"], ["claude"])

    def test_a_typed_model_command_moves_it_too(self):
        self.ev("message.received", None, to="maps", text="/model codex/gpt-9-astra", channel="web", owner=True)
        self.assertEqual(self.sess()["engine"], "codex")
        rows = views._items(self.st, self.last)
        self.assertEqual([(n, r.get("code")) for n, r in rows][-1:], [("maps", "engine")])   # the row, as the menu's
        self.assertEqual(self.sess()["engine_switch"], {"from": "claude", "to": "codex"})
        # and a process on Codex, as the menu: the running Claude Code would stay where it was
        self.assertEqual([a.get("do") for a in self.acts if a.get("do") in ("release", "spawn")], ["release", "spawn"])
        self.assertEqual(self.sess()["state"], "starting")

    def test_a_model_of_its_own_engine_changes_nothing_of_this(self):
        self.ev("session.model_set", "maps", model="opus", **OWN)
        self.assertNotIn("engine_switch", self.sess())
        self.assertEqual(views._items(self.st, self.last), [])

    def test_the_session_itself_does_not_change_its_engine(self):
        me = {"channel": "session", "owner": False, "sender": "maps"}
        why = self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **me)
        self.assertIn("changed by the owner and the hub", str(why))
        self.assertEqual(self.sess()["engine"], "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **me))   # its own engine's model: as before

    def test_a_system_session_moved_by_a_new_main_engine_gets_the_note(self):
        self.up("claude", "hub")
        self.ev("turn.started", "hub", marker="x")   # it has worked on Claude Code: there is something to go on with
        self.ev("turn.result", "hub", text="sorted the morning cards")
        self.ev("turn.stopped", "hub")
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        hub = self.st["sessions"]["hub"]
        self.assertEqual(hub["engine"], "codex")
        self.assertEqual([n for n, _ in views._items(self.st, self.last)], ["hub"])
        self.up("codex", "hub")
        note = self.st["messages"][self.st["sessions"]["hub"]["engine_note"]]
        self.assertIn("Claude Code -> Codex", note["text"])


class Talk(Base):
    """The note carries the talk since the session came to the engine it leaves (core/enginenote.py): what came to it,
    delivered, with who wrote it, and its own results, oldest first, long ones cut in the middle; its open cards and what
    it waits for; how to find what is older (hub show). What waits in its queue comes after the note anyway: not in it."""

    def from_session(self, text, sender="devops", to="maps"):
        self.ev("message.received", None, to=to, text=text, channel="session", owner=False, sender=sender)
        return max((m for m in self.st["messages"].values() if m["session"] == to and not m.get("from_owner")),
                   key=lambda m: m["created"])["id"]

    def talk_turn(self, mid, result):
        self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.result", "maps", text=result)
        self.ev("turn.stopped", "maps")

    def switch(self, model="codex/gpt-9-astra", engine="codex"):
        self.ev("session.model_set", "maps", model=model, **OWN)
        self.up(engine)
        return self.note()["text"]

    def test_both_sides_with_who_wrote_and_how_to_search(self):
        asked = self.send("tile zoom 5 for the north")
        self.talk_turn(asked, "tiled zoom 5, the seam is left")
        told = self.from_session("the bucket for the tiles is ready")
        self.talk_turn(told, "uploaded the tiles to the bucket")
        self.from_session("a note for the hub", to="hub")   # another session's: not its talk
        text = self.switch()
        for part in (f"{asked} from user: tile zoom 5 for the north", f"{told} from devops: the bucket for the tiles",
                     "you: tiled zoom 5", "you: uploaded the tiles", 'hub show maps --grep "', "hub show mN"):
            self.assertIn(part, text)
        self.assertNotIn("a note for the hub", text)
        self.assertLess(text.index("tile zoom 5"), text.index("you: tiled"))   # oldest first
        self.assertLess(text.index("you: tiled"), text.index("the bucket for"))

    def test_a_message_in_the_queue_is_not_repeated(self):
        busy = self.send("long job")
        self.ev("turn.started", "maps", marker=busy)
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        waiting = self.send("and then the legend")   # waits for the turn's end: it comes after the note
        self.ev("turn.result", "maps", text="migrated the store")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        text = self.note()["text"]
        self.assertIn("long job", text)
        self.assertIn("migrated the store", text)
        self.assertNotIn("and then the legend", text)
        self.assertEqual(self.st["messages"][waiting]["state"], "queued")

    def test_an_urgent_message_does_not_get_ahead_of_the_note(self):
        # a live switch (a copy of the owner's journal): the hub moved an executor to Codex and wrote "go on" with --now
        # while the new process came up; the urgent line went first, the note came mid-turn, after it was read
        self.talk_turn(self.send("audit the layout"), "measured the files")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        rush = self.send_now("the owner moved you to Codex, go on")
        self.up("codex")
        queued = sorted((m for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] in
                         ("queued", "typing")), key=reducer.queue_key)
        self.assertEqual([m["id"] for m in queued], [self.note()["id"], rush])

    def send_now(self, text):
        self.ev("message.received", None, to="maps", text=text, channel="cli", owner=True, now=True)
        return max((m for m in self.st["messages"].values() if m["session"] == "maps"), key=lambda m: m["created"])["id"]

    def test_back_carries_only_what_came_since_the_last_switch(self):
        first = self.send("cache zoom 3")
        self.talk_turn(first, "cached zoom 3")
        self.switch()
        self.talk_turn(self.note()["id"], "noted")
        there = self.send("fix the seam on Codex")
        self.talk_turn(there, "fixed the seam")
        back = self.switch("default", "claude")
        self.assertIn("fix the seam on Codex", back)
        self.assertIn("you: fixed the seam", back)
        self.assertNotIn("cache zoom 3", back)   # its earlier conversation on Claude Code has it
        self.assertNotIn("Your engine changed", back.split("\n", 1)[1])   # the earlier note is not its talk

    def test_a_long_last_result_keeps_its_start_and_end(self):
        self.talk_turn(self.send("first"), "short one " + "a" * 900)
        self.talk_turn(self.send("second"), "the start " + "b" * 5000 + " the end")
        text = self.switch()
        self.assertIn("the start", text)
        self.assertIn("the end", text)
        self.assertLess(len(text), 5000)
        self.assertNotIn("a" * 400, text)   # an earlier result keeps its head, as before

    def test_long_messages_are_cut_and_the_whole_stays_in_budget(self):
        for i in range(30):
            self.talk_turn(self.send(f"brief {i} " + "x" * 3000 + f" tail {i}"), f"done {i}")
        text = self.switch()
        self.assertIn("brief 29", text)
        self.assertIn("tail 29", text)   # the end of a long one is kept
        self.assertIn("done 29", text)
        self.assertNotIn("brief 0 ", text)   # the oldest do not fit
        self.assertLess(len(text), 16000)

    def test_open_cards_and_what_it_waits_for(self):
        self.talk_turn(self.send("plan the cache"), "planned")
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Put the cache on the CDN?", "options": [{"label": "Yes"}]}]})
        self.ev("session.waiting", "maps", text="devops: the bucket", **{"channel": "session", "owner": False,
                                                                        "sender": "maps"})
        text = self.switch()
        qid = self.sess()["asks"][-1]["id"]
        self.assertIn(f"{qid} — Put the cache on the CDN?", text)
        self.assertIn("devops: the bucket", text)

    def test_an_answered_card_is_not_open(self):
        self.talk_turn(self.send("plan the cache"), "planned")
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Put the cache on the CDN?", "options": [{"label": "Yes"}]}]})
        qid = self.sess()["asks"][-1]["id"]
        self.ev("permission.answered", "maps", request_id="r1", behavior="allow", answers={"Put the cache on the CDN?": "Yes"}, **OWN)
        self.assertFalse(self.sess().get("asks"))
        text = self.switch()
        self.assertNotIn(f"{qid} —", text)

    def test_a_key_in_the_talk_is_masked(self):
        key = "sk-ant-api03-" + "Q" * 40
        self.talk_turn(self.send(f"use the key {key} for the tiles"), "used it")
        text = self.switch()
        self.assertIn("use the key", text)
        self.assertNotIn(key, text)

    def test_a_key_where_a_long_item_is_cut_is_masked_whole(self):
        # masked before the cut: a key the cut splits would match neither half
        key = "sk-ant-api03-" + "R" * 40
        brief = "a" * 2380 + f" {key} " + "b" * 560
        result = "c" * 2380 + f" {key} " + "d" * 560
        self.talk_turn(self.send(brief), result)
        self.ev("session.waiting", "maps", text=f"devops to rotate {key}", channel="session", owner=False,
                sender="maps")
        text = self.switch()
        self.assertNotIn("R" * 12, text)

    def test_a_request_older_than_the_kept_results_is_left_out(self):
        # the log keeps the last results only: a request whose answer fell out of it would look unanswered
        for i in range(8):
            self.talk_turn(self.send(f"request {i}"), f"answer {i}")
        text = self.switch()
        self.assertIn("request 7", text)
        self.assertIn("answer 3", text)
        self.assertNotIn("request 2", text)
        self.assertNotIn("answer 2", text)

    def test_an_urgent_line_after_the_note_does_not_get_ahead_of_it(self):
        self.talk_turn(self.send("audit the layout"), "measured the files")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.ev("host.done", "maps", do="spawn", result="spawned", engine="codex")   # the note; the process still comes up
        rush = self.send_now("go on")
        self.ev("session.started", "maps")
        queued = sorted((m for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] in
                         ("queued", "typing")), key=reducer.queue_key)
        self.assertEqual([m["id"] for m in queued], [self.note()["id"], rush])
        self.assertNotIn("urgent", self.note())   # its place, not the urgent line's other effects (limit economy)

    def test_a_restart_hold_lets_the_note_through(self):
        from core import restart
        self.talk_turn(self.send("audit the layout"), "measured the files")
        self.switch()
        self.assertTrue(restart.lets_through(self.st, self.note()))

    def test_a_line_queued_before_the_switch_and_read_after_it_is_told_back(self):
        # made while the old engine's turn ran, delivered on the new one: the conversation it goes back to never saw it
        busy = self.send("long job")
        self.ev("turn.started", "maps", marker=busy)
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        late = self.send("and then the legend")
        self.ev("turn.result", "maps", text="migrated the store")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        self.talk_turn(self.note()["id"], "noted")
        self.talk_turn(late, "drew the legend")
        back = self.switch("default", "claude")
        self.assertIn("and then the legend", back)
        self.assertIn("drew the legend", back)

    def test_a_new_conversation_after_two_moves_gets_no_unanswered_requests(self):
        self.talk_turn(self.send("cache zoom 3"), "cached zoom 3")
        self.switch()
        self.talk_turn(self.note()["id"], "noted")
        self.talk_turn(self.send("fix the seam"), "fixed the seam")
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.ev("host.done", "maps", do="spawn", result="spawned", engine="claude", conversation="lost")
        text = self.note()["text"]
        self.assertIn("a new conversation on Claude Code", text)
        self.assertIn("fix the seam", text)
        self.assertNotIn("cache zoom 3", text)   # its answer went with the first move

    def test_a_note_of_an_earlier_core_is_not_talk(self):
        self.talk_turn(self.send("cache zoom 3"), "cached zoom 3")
        self.switch()
        self.note().pop("engine_at")   # as a core before the mark made it
        self.talk_turn(self.note()["id"], "noted")
        self.talk_turn(self.send("fix the seam"), "fixed the seam")
        back = self.switch("default", "claude")
        self.assertEqual(back.count("Your engine changed"), 1)

    def test_earlier_notes_are_not_talk(self):
        self.talk_turn(self.send("cache zoom 3"), "cached zoom 3")
        self.switch()
        self.talk_turn(self.note()["id"], "noted")
        self.switch("default", "claude")
        self.talk_turn(self.note()["id"], "noted")
        self.ev("session.started", "maps", session_id="s-new")   # /clear: a new conversation, no window
        self.talk_turn(self.send("tile the north"), "tiled the north")
        text = self.switch()
        self.assertEqual(text.count("Your engine changed"), 1)


class OneEngine(unittest.TestCase):
    def test_a_hub_with_one_engine_keeps_nothing(self):
        st, seq = reducer.empty(), 0
        for type, entity, data in (("session.requested", "maps", {"cwd": "/home/x/maps", "session_id": "s", **OWN}),
                                   ("host.done", "maps", {"do": "spawn", "result": "spawned", "engine": "claude"}),
                                   ("session.started", "maps", {}),
                                   ("turn.result", "maps", {"text": "done"})):
            seq += 1
            st, _, why = reducer.reduce(st, {"seq": seq, "ts": seq, "type": type, "entity": entity, "data": data})
            self.assertIsNone(why)
        self.assertFalse({"engine_log", "engines_seen"} & set(st["sessions"]["maps"]))


if __name__ == "__main__":
    unittest.main()
