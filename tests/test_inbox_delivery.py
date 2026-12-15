"""Core notices belong to a request. A replay must not invent delivery to an old process."""
import tests  # noqa: F401
import io
import json
import types
import unittest

from core import reducer, views
from hooks.hub_hook import translate
from hosts import codex, streamjson
from tests import test_minihub


OWNER = {"channel": "web", "owner": True}


def by(name):
    return {"channel": "session", "sender": name, "owner": False}


class Notices(unittest.TestCase):
    def setUp(self):
        self.st = reducer.empty()
        self.events, self.actions = [], []

    def ev(self, event_type, name=None, ts=None, **data):
        seq = self.st["seq"] + 1
        ts = ts if ts is not None else (self.events[-1]["ts"] if self.events else 1000) + 1
        event = {"seq": seq, "ts": ts, "type": event_type, "entity": name, "data": data, "src": "core"}
        self.events.append(event)
        self.st, self.actions, why = reducer.reduce(self.st, event)
        self.assertIsNone(why, (event_type, why))
        return f"m{seq}"

    def start(self, legacy=False, busy=True):
        self.ev("core.started", **({} if legacy else {"inbox_delivery": 1}))
        for name in ("desk", "worker"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name,
                    **({"kind": "hub"} if name == "desk" else {}), **OWNER)
            self.ev("session.started", name)
        if busy:
            self.head = self.ev("message.received", to="desk", text="prepare the report", **OWNER)
            self.ev("turn.started", "desk", marker=self.head)

    def sent(self, to="desk"):
        return [a["message"] for a in self.actions if a["do"] == "type" and a["session"] == to]

    def msg(self, mid):
        return self.st["messages"][mid]

    def timer(self, now):
        due = [t for t in reducer.pending_timers(self.st, now) if t[0] <= now and t[1] == "inbox:busy"]
        self.assertEqual(len(due), 1, due)
        deadline, name, attempt = due[0]
        self.ev("timer.fired", name, ts=now, attempt=attempt, n=attempt)
        return deadline, name, attempt

    def confirm(self, mid):
        self.ev("host.done", self.msg(mid)["session"], do="type", message=mid, attempt=1, result="sent")

    def owner_line(self, legacy=False):
        self.start(legacy=legacy)
        self.ev("turn.result", "desk", text="the first answer")
        self.ev("turn.started", "desk", prompt_head="busy")
        self.assertFalse(self.st["sessions"]["desk"].get("turn_owner"))
        mid = self.ev("message.received", to="desk", text="another observation", **OWNER)
        self.ev("message.weighed", mid, p=0.1, **OWNER)
        self.assertEqual(self.msg(mid)["attempt"], 0)
        self.assertFalse(self.msg(mid).get("urgent"))
        if legacy:
            snap = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot", "data": {"state": self.st}}
            self.st, self.events = reducer.replay([snap]), [snap]
            self.assertFalse(reducer.pending_timers(self.st, snap["ts"] + 60))
            self.ev("core.started", inbox_delivery=1)
            self.assertFalse(reducer.pending_timers(self.st, snap["ts"] + 60))
            # Only a turn observed by the new core may receive an automatic insertion.
            self.ev("turn.started", "desk", marker=self.head)
        return mid

    def read_at_host(self, engine, mid):
        # Only the process is a stand-in. Exercise each host's actual input and
        # its translation of the engine's read event back into a core fact.
        pipe = types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None, pid=1)
        if engine == "codex":
            host = codex.CodexHost.__new__(codex.CodexHost)
            proc = codex.CodexProcess(pipe, "s-desk", False)
            proc.thread, proc.turn = "thread", "running"
        else:
            host = streamjson.StreamHost.__new__(streamjson.StreamHost)
            proc = streamjson.StreamProcess(pipe)
        host.procs = {"desk": proc}
        (a,) = [a for a in self.actions if a["do"] == "type"]
        self.assertEqual(a["message"], mid)
        self.assertIn(f"[hub:{mid} from user]", a["text"])
        self.assertEqual(host.type("desk", a["text"], message=mid), "sent")
        self.assertEqual(host.type("desk", a["text"], message=mid), "already sent")
        item = json.loads(pipe.stdin.getvalue())
        self.confirm(mid)
        self.assertIn(mid, self.st["sessions"]["desk"]["inserted_unread"])
        if engine == "codex":
            self.assertEqual(item["method"], "turn/steer")
            self.assertEqual(item["params"]["expectedTurnId"], "running")
            event = {"type": "userMessage", "content": item["params"]["input"]}
            (fact,) = host._line("desk", {"method": "item/started", "params": {"item": event}})
            kind, name, data = fact
        else:
            self.assertEqual(item["message"]["role"], "user")
            name = "desk"
            kind, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": item["message"]["content"]})
        self.assertEqual((kind, name, data["marker"]), ("turn.started", "desk", mid))
        self.ev(kind, name, **data)

    def test_quiet_owner_reaches_the_running_turn_and_keeps_the_reply_on_both_hosts(self):
        for legacy in (False, True):
            for engine in ("codex", "claude"):
                with self.subTest(legacy=legacy, engine=engine):
                    self.setUp()
                    mid = self.owner_line(legacy)
                    turn = self.st["sessions"]["desk"]["turn_seq"]
                    self.timer(self.msg(mid)["created"] + 30)
                    self.read_at_host(engine, mid)
                    sess = self.st["sessions"]["desk"]
                    self.assertEqual((sess["turn_seq"], sess["turn_root"], sess["turn_owner"]), (turn, mid, True))
                    self.assertNotIn(mid, sess.get("inserted_unread", []))
                    self.assertEqual(self.msg(mid)["from"], {"kind": "owner"})
                    self.assertEqual(self.msg(mid)["attempt"], 1)
                    late = {"seq": self.st["seq"] + 1, "ts": self.events[-1]["ts"] + 1, "type": "message.routed",
                            "entity": mid, "data": {"route": "now", **by("desk")}}
                    _, actions, why = reducer.reduce(self.st, late)
                    self.assertTrue(why)
                    self.assertFalse(actions)
                    self.ev("turn.result", "desk", text="Here is the answer to your observation.")
                    self.assertEqual(self.st["sessions"]["desk"]["owner_out"], self.st["seq"])
                    self.assertEqual(self.sent(), [])
                    self.assertEqual(reducer.replay(self.events), self.st)

    def test_manual_route_of_an_owner_letter_first_leaves_nothing_for_the_timer(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="one more thing", **OWNER)
        self.ev("message.weighed", mid, p=0.1, **OWNER)
        self.ev("message.routed", mid, route="now", **by("desk"))
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.ev("timer.fired", "inbox:busy", ts=self.msg(mid)["created"] + 30, attempt=0)
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.msg(mid)["attempt"], 1)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], mid)

    def test_quiet_busy_inbox_drains_more_than_ten_with_one_timer_even_after_upgrade(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.setUp()
                self.start(legacy=legacy)
                mids = []
                for i in range(14):
                    mid = self.ev("message.received", to="desk", text=f"report {i}", **by("worker"))
                    self.ev("message.weighed", mid, p=0.01, **OWNER)
                    mids.append(mid)
                if legacy:
                    old = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot",
                           "data": {"state": self.st}}
                    self.st = reducer.replay([old])
                    self.events = [old]
                    self.ev("core.started", inbox_delivery=1)
                    self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
                    self.assertFalse(self.sent())
                    self.ev("turn.started", "desk", marker=self.head)
                now = self.events[-1]["ts"]
                if not legacy:
                    self.assertFalse(any(t[0] <= now for t in reducer.pending_timers(self.st, now)))
                deadline, timer, attempt = self.timer(now + 31)
                self.assertLessEqual(deadline, self.msg(mids[0])["created"] + 30)
                self.assertEqual(self.sent(), mids)
                for mid in mids:
                    self.confirm(mid)
                    self.assertEqual(self.msg(mid)["state"], "delivered")
                    self.assertEqual(self.msg(mid)["urgency"], 0.01)
                self.ev("timer.fired", timer, attempt=attempt)
                self.assertFalse(self.sent())
                self.ev("turn.started", "desk", marker=mids[0], also=mids[1:])
                self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
                self.ev("turn.stopped", "desk")
                self.assertFalse(self.sent())
                self.assertEqual(self.st, reducer.replay(self.events))

    def test_a_manual_push_beats_the_deadline_and_a_stale_timer_cannot_repeat_it(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="report", **by("worker"))
        timers = reducer.pending_timers(self.st, self.events[-1]["ts"])
        self.assertTrue(timers)
        self.ev("message.inject", mid, **OWNER)
        self.assertEqual(self.sent(), [mid])
        due, timer, attempt = timers[0]
        self.ev("timer.fired", timer, ts=due, attempt=attempt)
        self.assertFalse(self.sent())
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_deadline_skips_a_task_a_command_and_an_aside_without_starting_or_finishing_them(self):
        self.start(busy=False)
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.ev("turn.started", "worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        detail = self.ev("message.received", to="worker", text="a detail of that task", **by("desk"))
        command = self.ev("message.received", to="worker", text="/compact", **OWNER)
        aside = self.ev("message.received", to="worker", text="no wake", fyi=True, **OWNER)
        mid = self.ev("message.received", to="worker", text="a plain letter", **by("other"))
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent("worker"), [mid])
        self.confirm(mid)
        self.assertEqual(self.msg(aside)["state"], "delivered")
        self.assertEqual(self.msg(command)["state"], "queued")
        self.assertEqual(self.msg(job)["state"], "queued")
        self.assertEqual(self.msg(detail)["state"], "queued")
        self.assertFalse(self.st["sessions"]["worker"].get("delegation"))
        self.ev("turn.result", "worker", text="unrelated")
        self.assertEqual(self.sent("worker"), [job])
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "working")

    def test_two_waiting_askers_still_receive_their_reply_when_their_letters_arrive_mid_turn(self):
        self.start(busy=False)
        for name in ("left", "right"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name, **OWNER)
            self.ev("session.started", name)
        first = self.ev("message.received", to="worker", text="first", **by("left"))
        self.ev("session.waiting", "left", text="worker", **by("left"))
        self.ev("turn.started", "worker", marker=first)
        second = self.ev("message.received", to="worker", text="second", **by("right"))
        self.ev("session.waiting", "right", text="worker", **by("right"))
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent("worker"), [second])
        self.confirm(second)   # no separate turn hook
        self.ev("turn.result", "worker", text="Here is the complete report on both questions, everything is ready.")
        relays = [m["session"] for m in self.st["messages"].values() if m.get("relay")]
        self.assertCountEqual(relays, ["left", "right"])

    def test_closed_tasks_report_is_still_delivered_without_changing_the_active_chain(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        reply = self.ev("turn.result", "worker", text="complete") + "x1"
        self.ev("delegation.done", "d" + job[1:], **by("desk"))
        other = self.ev("message.received", to="desk", text="important update", **OWNER)
        self.ev("message.inject", other, **OWNER)
        self.ev("turn.started", "desk", marker=other)
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent(), [reply])
        self.confirm(reply)
        self.ev("turn.started", "desk", marker=reply)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], other)
        self.assertEqual(self.msg(reply)["task"], "d" + job[1:])
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "done")

    def failed(self, name="job", who="desk"):
        self.ev("task.run_requested", name, task="make report", **by(who))
        return self.ev("task.run_failed", name, reason="copy unavailable")

    def raise_job(self, name="job", who="desk"):
        self.ev("task.run_requested", name, task="try report again", **by(who))
        self.ev("session.requested", name, executor=True, raised_by=who, cwd="/w", session_id="s-" + name)
        return self.ev("delegation.created", session=name, for_session=who, context="report", **by(who))

    def command(self, name="desk"):
        mid = self.ev("run.requested", name, command="check", cwd="/w", until_at=4800, **by(name))
        rid = "run" + mid[1:]
        self.ev("core.run_started", rid, how="unit")
        return rid

    def approve(self, tool):
        self.ev("tools.granted", "worker", tool=tool, **by("desk"))
        return self.ev("tools.approved", "worker", tool=tool, **OWNER)

    def handed_in(self):
        self.start()
        job = self.raise_job()
        self.ev("session.started", "job")
        self.ev("turn.started", "job", marker=job)
        self.ev("turn.result", "job", text="first report")
        self.ev("turn.stopped", "job")
        return "d" + job[1:]

    def resume(self, did):
        mid = self.ev("message.received", to="job", text="check again", about=did, wake=True, **by("desk"))
        self.ev("turn.started", "job", marker=mid)
        self.assertEqual(self.st["sessions"]["job"]["delegation"], did)
        self.assertEqual(self.st["delegations"][did]["state"], "replied")
        return mid

    def current_worker(self):
        did = self.handed_in()
        self.ev("core.started", inbox_delivery=1)
        self.st["sessions"]["job"]["engine"] = "codex"
        return did

    def test_hub_and_claude_keep_safe_results_in_the_requesting_turn(self):
        for name, engine in (("desk", "codex"), ("worker", "claude"), ("desk", "claude")):
            with self.subTest(name=name, engine=engine):
                self.setUp()
                self.start(busy=False)
                self.ev("core.started", inbox_delivery=1)
                self.st["sessions"][name]["engine"] = engine
                head = self.ev("message.received", to=name, text="first", **OWNER)
                self.ev("turn.started", name, marker=head)
                rid = self.command(name)
                mid = self.ev("core.run_ended", rid, reason="exit", code=0)
                self.assertEqual(self.sent(name), [mid])
                self.confirm(mid)
                self.assertEqual(self.msg(mid)["state"], "delivered")
                if engine == "codex":
                    self.ev("turn.started", name, marker=mid)
                self.assertEqual(self.st["sessions"][name]["turn_marker"], head)
                rid = self.command(name)
                now = self.ev("message.received", to=name, text="second", now=True, **OWNER)
                late = self.ev("core.run_ended", rid, reason="exit", code=0)
                self.assertEqual(self.sent(name), [])
                self.ev("turn.started", name, marker=now)
                self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
                self.assertEqual(self.msg(late)["state"], "queued")
                self.ev("session.exited", name, code=1)
                self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_codex_recovers_only_unread_results_and_never_steals_an_fyi(self):
        did = self.current_worker()
        self.resume(did)
        aside = self.ev("message.received", to="job", text="for later", fyi=True, **OWNER)
        read, lost = [self.ev("core.run_ended", self.command("job"), reason="exit", code=0) for _ in range(2)]
        for mid in (read, lost):
            self.confirm(mid)
        self.ev("turn.started", "job", marker=read)
        self.assertEqual(self.msg(aside)["state"], "aside")
        self.ev("session.exited", "job", code=1)
        self.assertEqual((self.msg(read)["state"], self.msg(lost)["state"]), ("delivered", "queued"))
        self.assertNotIn("auto_insert", self.msg(lost))

    def test_stopped_results_group_for_the_raiser_and_ride_with_manual_fyi_once(self):
        did = self.current_worker()
        self.resume(did)
        self.ev("session.compacting", "job", on=True)
        ids = [self.command("job") for _ in range(2)]
        ended = [self.ev("core.run_ended", rid, reason="exit", code=0) for rid in ids]
        self.ev("session.stop_requested", "job", **by("desk"))
        self.assertEqual([self.msg(mid)["state"] for mid in ended], ["failed", "failed"])
        notes = [m for m in self.st["messages"].values() if m["session"] == "desk" and m["state"] == "aside"
                 and all(rid in m["text"] for rid in ids)]
        self.assertEqual(len(notes), 1)
        mid = self.ev("message.fyi_now", "desk", **OWNER)
        self.assertEqual(self.sent("desk"), [mid])
        self.assertEqual(self.msg(notes[0]["id"])["state"], "delivered")
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.sent("desk"), [])

    def test_compaction_blocks_both_a_run_and_its_retry_until_safe(self):
        did = self.current_worker()
        head = self.resume(did)
        run = self.command("job")
        self.ev("session.compacting", "job", on=True)
        mid = self.ev("core.run_ended", run, reason="exit", code=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("session.compacted", "job")
        self.assertEqual(self.sent("job"), [mid])
        self.ev("host.error", "job", do="type", message=mid, attempt=1)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.compacting", "job", on=True)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("session.compacting", "job", on=False)
        self.timer(self.events[-1]["ts"] + 1)
        self.assertEqual(self.sent("job"), [mid])
        self.ev("host.done", "job", do="type", message=mid, attempt=2, result="sent")
        self.ev("turn.started", "job", marker=mid)
        sess = self.st["sessions"]["job"]
        self.assertEqual((sess["turn_marker"], sess["delegation"]), (head, did))
        self.assertFalse(sess.get("run_unread"))
        self.ev("turn.result", "job", text="done")
        self.assertEqual(self.sent("job"), [])
        self.assertEqual(self.st["delegations"][did]["reply"], "done")

    def test_unread_owner_input_and_a_changed_chain_hold_the_outcome(self):
        self.start(busy=False)
        self.ev("core.started", inbox_delivery=1)
        self.st["sessions"]["worker"]["engine"] = "codex"
        head = self.ev("message.received", to="worker", text="first", **OWNER)
        self.ev("turn.started", "worker", marker=head)
        run = self.command("worker")
        now = self.ev("message.received", to="worker", text="second", now=True, **OWNER)
        mid = self.ev("core.run_ended", run, reason="exit", code=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.started", "worker", marker=now)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertEqual(self.st["sessions"]["worker"]["turn_root"], now)

    def test_a_neighbours_fyi_does_not_consume_the_answer_an_executor_is_waiting_for(self):
        did = self.handed_in()
        self.resume(did)
        question = self.ev("message.received", to="worker", text="which version?", **by("job"))
        self.ev("turn.started", "worker", marker=question)
        self.ev("turn.result", "job", text="waiting for the version")
        self.ev("turn.stopped", "job")
        note = self.ev("message.received", to="job", text="build started", fyi=True, **by("worker"))
        self.ev("turn.started", "job", marker=self.msg(note)["with"])
        self.assertIn("worker", self.st["sessions"]["job"].get("questions", {}))
        self.ev("turn.result", "job", text="noted")
        self.assertEqual(self.st["delegations"][did]["reply"], "waiting for the version")
        answer = self.ev("message.received", to="job", text="version two", **by("worker"))
        self.ev("turn.started", "job", marker=answer)
        self.assertEqual(self.st["sessions"]["job"]["delegation"], did)
        self.ev("turn.result", "job", text="use version two")
        self.assertEqual(self.st["delegations"][did]["reply"], "use version two")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_followup_receives_each_command_in_that_turn_and_answers_the_named_task_once(self):
        did = self.handed_in()
        other = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        self.ev("turn.started", "job", marker=other)
        self.ev("turn.result", "job", text="other report")
        self.ev("turn.stopped", "job")
        head = self.resume(did)
        turn = self.st["seq"]
        for i in range(6):
            mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=i % 2, tail="checked")
            self.assertEqual(self.sent("job"), [mid])
            if i % 2:
                self.confirm(mid)
            self.ev("turn.started", "job", marker=mid)
            self.confirm(mid)
            self.assertEqual((self.msg(mid)["state"], self.msg(mid)["attempt"]), ("delivered", 1))
            sess = self.st["sessions"]["job"]
            self.assertEqual((sess["turn_seq"], sess["turn_head"], sess["delegation"]), (turn, head, did))
        self.ev("turn.result", "job", text="updated report")
        self.ev("turn.stopped", "job")
        self.assertEqual(self.sent("job"), [])
        replies = [m for m in self.st["messages"].values() if m.get("task") == did and m["session"] == "desk"]
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[-1]["text"], "updated report")
        self.assertEqual(self.st["delegations"]["d" + other[1:]]["reply"], "other report")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_followup_retries_only_the_failed_input_and_keeps_a_manual_push(self):
        did = self.handed_in()
        self.resume(did)
        mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=1)
        self.ev("host.error", "job", do="type", message=mid, attempt=1)
        self.assertEqual(self.msg(mid)["attempt"], 1)
        self.timer(self.events[-1]["ts"] + 30)
        self.assertEqual(self.sent("job"), [mid])
        self.confirm(mid)  # late receipt from the failed attempt
        self.assertEqual(self.msg(mid)["state"], "typing")
        self.ev("host.done", "job", do="type", message=mid, attempt=2, result="sent")
        self.ev("dialog.opened", "job")
        next_mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=0)
        self.ev("message.routed", next_mid, route="now", **by("desk"))
        self.ev("dialog.closed", "job")
        self.assertEqual(self.sent("job"), [next_mid])
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 40, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.assertEqual([self.msg(m)["attempt"] for m in (mid, next_mid)], [2, 1])

    def test_a_prior_turns_command_waits_even_on_the_same_working_task_or_without_a_task(self):
        for tasked in (True, False):
            with self.subTest(tasked=tasked):
                self.setUp()
                self.start()
                head = (self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
                        if tasked else self.ev("message.received", to="worker", text="first", **OWNER))
                self.ev("turn.started", "worker", marker=head)
                run = self.command("worker")
                self.ev("turn.result", "worker", text="")
                self.ev("turn.stopped", "worker")
                self.ev("turn.started", "worker")
                mid = self.ev("core.run_ended", run, reason="exit", code=0)
                self.assertEqual(self.sent("worker"), [])
                self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 60, attempt=0)
                self.assertEqual(self.sent("worker"), [])
                self.assertEqual(self.msg(mid)["state"], "queued")
                self.ev("turn.stopped", "worker")
                self.assertEqual(self.sent("worker"), [mid])

    def test_a_tool_restart_before_the_assignment_was_read_does_not_answer_it_twice(self):
        self.start()
        self.ev("turn.started", "worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": [], "server": {}}})
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        connected = self.ev("turn.stopped", "worker") + "x2"
        self.ev("turn.result", "worker", text="earlier work")
        self.ev("session.started", "worker")
        self.assertEqual(self.sent("worker"), [job])
        self.ev("turn.started", "worker", marker=job)
        self.ev("turn.result", "worker", text="the report")
        self.assertEqual(self.sent("worker"), [connected])
        self.ev("turn.started", "worker", marker=connected)
        self.ev("turn.result", "worker", text="already answered")
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["reply"], "the report")

    def test_a_real_child_reply_waits_for_its_parent_without_stealing_a_waiting_senders_answer(self):
        self.start()
        self.ev("session.requested", "peer", cwd="/w", session_id="s-peer", **OWNER)
        self.ev("session.started", "peer")
        head = self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
        self.ev("turn.started", "worker", marker=head)
        child = self.raise_job(who="worker")
        self.ev("session.started", "job")
        self.ev("turn.started", "job", marker=child)
        self.ev("turn.result", "worker", text="first report")
        question = self.ev("message.received", to="worker", text="other question", **by("peer"))
        self.ev("session.waiting", "peer", text="worker", **by("peer"))
        self.ev("turn.started", "worker", marker=question)
        report = self.ev("turn.result", "job", text="the child's report") + "x1"
        detail = self.ev("message.received", to="worker", text="detail", **by("job"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.result", "worker", text="This is the answer to the other question the peer asked.")
        self.assertEqual(self.sent("worker"), [report])
        self.assertEqual(self.msg(detail)["state"], "queued")
        self.ev("turn.started", "worker", marker=report)
        self.ev("turn.result", "worker", text="second report")
        self.assertEqual(self.st["delegations"]["d" + head[1:]]["reply"], "second report")
        self.assertEqual([m["session"] for m in self.st["messages"].values() if m.get("relay")], ["peer"])

    def test_retry_cannot_be_overtaken_by_the_same_sender_but_another_sender_is_independent(self):
        self.start()
        first = self.ev("message.received", to="desk", text="first", **by("worker"))
        second = self.ev("message.received", to="desk", text="second", **by("worker"))
        separate = self.ev("message.received", to="desk", text="separate", **OWNER)
        self.timer(self.msg(first)["created"] + 30)
        self.assertEqual(self.sent(), [first])
        self.ev("host.error", "desk", do="type", message=first, attempt=1)
        retry = self.events[-1]["ts"] + 30
        self.timer(self.msg(separate)["created"] + 30)
        self.assertEqual(self.sent(), [separate])
        self.confirm(separate)
        self.assertEqual(self.timer(retry)[0], retry)
        self.assertEqual(self.sent(), [first, second])

    def close_job(self):
        did = self.handed_in()
        handoff = self.ev("delegation.done", did, **by("desk"))
        self.ev("turn.started", "job", marker=handoff)
        return self.ev("turn.result", "job", text="HANDOFF-DONE\ncompleted")

    def test_a_closed_executors_handoff_stays_in_history_and_only_its_report_is_typed(self):
        mid = self.close_job()
        self.assertEqual(self.msg(mid).get("reason"), "superseded")
        self.assertIn("completed", self.msg(mid)["text"])
        self.assertEqual(self.msg(mid)["attempt"], 0)
        self.ev("turn.stopped", "desk")
        (report,) = self.sent()
        self.assertIn("first report", self.msg(report)["text"])
        self.ev("turn.started", "desk", marker=report)
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())

    def test_a_closed_tasks_standalone_reminder_expires_but_the_letter_and_detail_do_not(self):
        self.start(busy=False)
        self.ev("session.requested", "peer", cwd="/w", session_id="s-peer", **OWNER)
        self.ev("session.started", "peer")
        self.ev("turn.started", "peer")
        task = self.ev("delegation.created", session="worker", for_session="peer", context="job", **by("peer"))
        self.ev("turn.started", "worker", marker=task)
        actual = self.ev("message.received", to="peer", text="the final report", **by("worker"))
        reminder = self.ev("turn.result", "worker", text="the final report") + "x1"
        detail = self.ev("message.received", to="peer", text="one more thing", **by("worker"))
        self.ev("delegation.done", "d" + task[1:], **by("peer"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual(self.sent("peer"), [actual, detail])
        self.assertEqual(self.msg(reminder).get("reason"), "superseded")
        self.ev("turn.started", "peer", marker=actual, also=[detail])
        self.ev("turn.stopped", "peer")
        self.assertFalse(self.sent("peer"))

    def test_raiser_gets_the_failure_once_in_its_turn(self):
        self.start()
        mid = self.failed()
        self.assertEqual(self.sent(), [mid])
        self.assertTrue(self.msg(mid)["injected"])
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
        self.assertFalse(self.st["delegations"])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.raise_job()
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_a_failed_write_waits_for_normal_delivery_instead_of_losing_the_outcome(self):
        self.start()
        mid = self.ev("core.run_ended", self.command(), reason="exit", code=1)
        self.assertEqual(self.sent(), [mid])
        self.ev("host.error", "desk", do="type", message=mid, attempt=1, error="no process")
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertFalse(self.msg(mid).get("injected"))
        self.assertEqual(self.sent(), [])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], mid)

    def test_the_host_confirmed_the_insert_but_no_separate_prompt_hook_fired(self):
        self.start()
        mid = self.failed()
        self.assertEqual(self.msg(mid)["state"], "typing")
        self.ev("host.done", "desk", do="type", message=mid, attempt=1, result="sent")
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertIn(mid, self.st["sessions"]["desk"]["inserted_unread"])
        self.ev("host.done", "desk", do="type", message=mid, attempt=1, result="sent")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.st["sessions"]["desk"]["inserted_unread"], [mid])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_waiting_failure_is_withdrawn_only_after_the_matching_retry(self):
        self.start()
        self.ev("dialog.opened", "desk")
        stale = self.failed()
        current = self.failed("other")
        self.raise_job("independent")
        self.assertEqual(self.msg(stale)["state"], "queued")
        self.raise_job()
        self.assertEqual(self.msg(stale)["state"], "failed")
        self.assertEqual(self.msg(stale)["attempt"], 0)
        self.assertIn("copy unavailable", self.msg(stale)["text"])
        self.ev("dialog.closed", "desk")
        self.assertEqual(self.sent(), [current])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertTrue(all(d["state"] == "working" for d in self.st["delegations"].values()))
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_same_name_with_a_different_raiser_does_not_resolve_the_failure(self):
        self.start()
        self.ev("dialog.opened", "desk")
        mid = self.failed()
        self.raise_job(who="worker")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.assertNotIn("injected", self.msg(mid))

    def test_only_the_latest_failure_of_the_same_request_needs_attention(self):
        self.start()
        self.ev("dialog.opened", "desk")
        previous = self.failed()
        latest = self.failed()
        self.ev("dialog.closed", "desk")
        self.assertEqual(self.sent(), [latest])
        self.assertEqual(self.msg(previous)["state"], "failed")

    def test_a_cancelled_executor_no_longer_awaits_a_queue_decision(self):
        self.start()
        self.ev("task.queue_paused", why="triage", **OWNER)
        mid = self.ev("task.run_requested", "extra", task="collect notes", **by("worker"))
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("task.run_cancelled", "extra", **by("worker"))
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())

    def test_runs_end_once_in_the_callers_turn_and_never_steal_another_task(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        work, helper = self.command("worker"), self.command()
        error = self.ev("core.run_ended", helper, reason="exit", code=127)
        self.assertEqual(self.sent(), [error])
        self.assertEqual(self.sent("worker"), [])
        self.assertNotIn("for_delegation", self.msg(error))
        self.assertEqual(self.st["hub_runs"][work]["state"], "running")
        ok = self.ev("core.run_ended", work, reason="exit", code=0, tail="passed")
        self.assertEqual(self.sent("worker"), [ok])
        self.assertEqual(self.sent(), [])
        self.assertIn("passed", self.msg(ok)["text"])
        self.ev("turn.started", "worker", marker=ok)
        did = "d" + job[1:]
        self.assertEqual(self.st["sessions"]["worker"]["delegation"], did)
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("turn.started", "desk", marker=error)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_an_outcome_for_an_earlier_turn_keeps_normal_delivery(self):
        self.start()
        rid = self.command()
        self.ev("turn.stopped", "desk")
        other = self.ev("message.received", to="desk", text="another matter", **OWNER)
        self.ev("turn.started", "desk", marker=other)
        mid = self.ev("core.run_ended", rid, reason="exit", code=1)
        self.assertEqual(self.sent(), [])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.assertEqual(self.msg(mid)["re"], self.head)

    def test_closing_the_task_withdraws_the_hubs_copy_but_keeps_the_owners_reply(self):
        self.start()
        job = self.ev("delegation.created", session="worker", context="report", **{"for": self.head}, **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        status = self.ev("turn.result", "worker", text="the report")
        did = "d" + job[1:]
        self.assertEqual(self.msg(status)["state"], "queued")
        self.ev("delegation.done", did, **by("desk"))
        self.assertEqual(self.msg(status)["state"], "failed")
        self.assertEqual(self.st["delegations"][did]["reply"], "the report")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_a_stopped_task_reaches_its_waiting_setter_in_the_same_chain(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        status = self.ev("turn.result", "worker", text="", is_error=True, subtype="error_during_execution")
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "stopped")
        self.assertEqual(self.sent(), [status])
        self.ev("turn.started", "desk", marker=status)
        self.assertFalse(self.st["sessions"]["desk"].get("delegation"))
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_only_a_boolean_opt_in_changes_started_data_and_the_queue(self):
        from core.daemon import Hub
        hub = types.SimpleNamespace(host=None, app_release=lambda: None)
        for value in (None, False, "abc", -1, 0, 1, 10 ** 30, {}, [], True):
            with self.subTest(value=value):
                self.setUp()
                self.start(legacy=True, busy=False)
                hub.config = {"inbox_delivery": value}
                data = Hub.started_data(hub)
                self.assertEqual("inbox_delivery" in data, value is True)
                self.ev("core.started", **data)
                mid = self.ev("message.received", to="worker", fyi=True, text="the input changed", **by("desk"))
                self.assertEqual(bool(self.sent("worker")), value is True)
                if value is not True:
                    self.assertEqual(self.msg(mid)["state"], "aside")
                self.assertEqual(reducer.replay(self.events), self.st)

    def test_a_rollback_snapshot_and_old_timers_cannot_enable_automatic_delivery(self):
        self.start()
        self.st["started_seq"] += 1   # a previous binary kept unknown keys
        self.ev("message.received", to="worker", text="the input changed", fyi=True, **by("desk"))
        self.assertEqual(self.sent("worker"), [])
        self.ev("message.received", to="desk", text="a letter", **by("worker"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual(self.sent(), [])

    def test_the_deadline_cannot_interrupt_a_compaction_or_a_service_turn(self):
        self.start()
        self.ev("session.compacting", "desk", on=True)
        letter = self.ev("message.received", to="desk", text="a letter", **by("worker"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual(self.sent(), [])
        self.ev("session.compacted", "desk")
        self.timer(self.events[-1]["ts"] + 1)
        self.assertEqual(self.sent(), [letter])
        self.ev("turn.started", "desk", marker=letter)
        self.ev("turn.result", "desk", text="done")
        self.ev("message.received", to="desk", text="changed", fyi=True, **by("worker"))
        carrier, = self.sent()
        self.ev("turn.started", "desk", marker=carrier)
        letter = self.ev("message.received", to="desk", text="a new question", **by("worker"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual(self.sent(), [])
        self.ev("turn.result", "desk", text="noted")
        self.assertEqual(self.sent(), [letter])

    def test_an_unread_timed_owner_message_holds_the_codex_outcome(self):
        self.start()
        self.ev("engines.set", channel="core", main="claude", allowed=["claude", "codex"])
        self.st["sessions"]["desk"]["engine"] = "codex"
        run = self.command()
        change = self.ev("message.received", to="desk", text="change the input", **OWNER)
        self.timer(self.events[-1]["ts"] + 30)
        self.confirm(change)
        old = self.ev("core.run_ended", run, reason="exit", code=1)
        self.assertEqual(self.sent(), [])
        self.ev("turn.started", "desk", marker=change)
        self.assertEqual(self.st["sessions"]["desk"]["turn_marker"], change)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], change)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [old])

    def test_a_codex_crash_before_the_read_preserves_an_ordinary_letter_once(self):
        self.start()
        self.ev("engines.set", channel="core", main="claude", allowed=["claude", "codex"])
        self.st["sessions"]["desk"]["engine"] = "codex"
        letter = self.ev("message.received", to="desk", text="a letter", **by("worker"))
        self.timer(self.events[-1]["ts"] + 30)
        self.confirm(letter)
        self.ev("session.exited", "desk", code=1)
        self.assertEqual(self.msg(letter)["state"], "queued")
        self.ev("session.started", "desk")
        self.assertEqual(self.sent(), [letter])
        self.ev("turn.started", "desk", marker=letter)
        self.ev("session.exited", "desk", code=1)
        self.assertEqual(self.msg(letter)["state"], "delivered")

    def test_an_unrelated_command_cannot_finish_a_task_carried_over_an_empty_result(self):
        self.start()
        rid = self.command("worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        did = "d" + job[1:]
        self.ev("turn.started", "worker", marker=job)
        old = self.ev("core.run_ended", rid, reason="exit", code=1)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.result", "worker", text="")
        self.assertEqual(self.sent("worker"), [old])
        self.ev("turn.started", "worker", marker=old)
        self.ev("turn.result", "worker", text="old command failed")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("turn.stopped", "worker")
        self.ev("turn.started", "worker")
        self.ev("turn.result", "worker", text="the real report")
        self.assertEqual(self.st["delegations"][did]["reply"], "the real report")
        replies = [m for m in self.st["messages"].values() if m.get("task") == did and m["session"] == "desk"]
        self.assertEqual(len(replies), 1)
        self.assertIn("the real report", replies[0]["text"])

    def test_approval_is_history_at_the_recipient_without_a_turn_for_the_hub(self):
        self.start(busy=False)
        self.ev("catalog.loaded", tools={t: {"kind": "mcp", "risk": ["external"]} for t in ("a", "b")})
        for t in ("a", "b"):
            mid = self.approve(t)
            self.assertEqual(self.sent(), [])
            self.assertNotIn(mid, self.st["messages"])
        reader = views.Reader()
        reader.feed_all(self.events)
        rows = reader.timeline("worker")["items"]
        for e in self.events:
            if e["type"] == "tools.approved":
                self.assertEqual(len([r for r in rows if r["seq"] == e["seq"] and r["kind"] == "sys"]), 1)
        self.assertCountEqual(self.st["sessions"]["worker"]["tools"], ["a", "b"])
        self.assertEqual(reader.state, self.st)

    def test_an_approval_for_a_sleeping_session_keeps_the_asleep_note_as_information(self):
        self.start(busy=False)
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        self.ev("session.parked", "worker", channel="core", why="idle")
        self.ev("tools.approved", "worker", tool="docs", **OWNER)
        self.assertFalse(self.sent())
        self.assertEqual(self.st["sessions"]["worker"]["state"], "parked")
        self.assertEqual([m["state"] for m in self.st["messages"].values() if m["session"] == "desk"], ["aside"])

    def test_a_tool_request_is_obsolete_when_the_decision_passes_to_the_owner(self):
        self.start()
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        mid = self.ev("tools.requested", "worker", tool="docs", why="urgent error", **by("worker"))
        self.assertEqual(self.sent(), [])
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.assertEqual(self.st["sessions"]["worker"]["requests"][0]["state"], "needs-owner")
        self.ev("tools.approved", "worker", tool="docs", **OWNER)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_a_login_withdraws_only_the_wait_it_resolved(self):
        self.start()
        mid = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"},
                      addr={"docs": {"fp": "aaa"}}) + "a1"
        self.ev("session.mcp", "desk", servers={"docs": "connected"}, addr={"docs": {"fp": "bbb"}})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "pending"})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        again = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.assertEqual(self.sent(), [again])

    def test_a_login_already_in_progress_does_not_prompt_the_coordinator_again(self):
        self.start()
        mid = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("mcp.login_requested", server="docs", session="worker", **by("desk"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent(), [])
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")

    def test_a_failed_insert_is_retried_after_a_delay_if_the_turn_is_still_busy(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="report", **by("worker"))
        self.timer(self.events[-1]["ts"] + 31)
        self.ev("host.error", "desk", do="type", message=mid, attempt=1, error="no process")
        failed_at = self.events[-1]["ts"]
        self.assertFalse(any(t[0] <= failed_at for t in reducer.pending_timers(self.st, failed_at)))
        self.timer(failed_at + 31)
        self.assertEqual(self.sent(), [mid])
        self.ev("host.done", "desk", do="type", message=mid, attempt=2, result="sent")
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())
        self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_the_same_login_wait_is_not_repeated_or_lost_after_a_change_of_servers(self):
        self.start()
        first = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("session.mcp", "worker", servers={})
        again = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("session.mcp", "worker", servers={"docs": "needs-auth"})
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [again])
        self.assertEqual(self.msg(first)["state"], "failed")

    def test_a_failed_reconnect_is_obsolete_when_the_server_is_up_again(self):
        self.start()
        self.ev("session.mcp", "worker", servers={"docs": "failed"})
        mid = self.ev("session.mcp_reconnected", "worker", server="docs", ok=False, error="refused")
        self.ev("session.mcp", "desk", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_legacy_snapshot_reconciles_unsent_only_and_does_not_inject_into_a_dead_process(self):
        self.start(legacy=True)
        old, keep = self.failed(), self.failed("pending")
        self.raise_job()
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        approved = self.approve("docs")
        login = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("mcp.logged_in", "worker", server="docs")
        for mid in (old, keep, approved, login):
            self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertEqual(reducer.replay(self.events), self.st)
        snapshot = {"seq": self.st["seq"], "ts": 1010, "type": "core.snapshot", "data": {"state": self.st}}
        self.st = reducer.replay([snapshot])
        self.events = [snapshot]
        self.ev("core.started", inbox_delivery=1)
        self.assertEqual(self.sent(), [])
        for mid in (old, approved, login):
            self.assertEqual((self.msg(mid)["state"], self.msg(mid)["attempt"]), ("failed", 0))
        self.assertEqual(self.msg(keep)["state"], "queued")
        self.ev("core.started", inbox_delivery=1)
        self.ev("session.exited", "desk", why="reconcile")
        self.ev("session.started", "desk")
        self.assertEqual(self.sent(), [keep])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_session_text_and_fields_cannot_bypass_the_watchdog(self):
        self.start()
        ordinary = self.ev("message.received", to="desk", text="error: could not raise executor",
                           notice={"kind": "task.run_failed"}, **by("worker"))
        self.assertEqual(self.sent(), [])
        self.ev("message.weighed", ordinary, p=0.05, **OWNER)
        urgent = self.ev("message.received", to="desk", text="progress?", **OWNER)
        self.ev("message.inject", urgent, **OWNER)
        self.assertEqual(self.sent(), [urgent])
        self.ev("turn.started", "desk", marker=urgent)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [ordinary])
        self.assertEqual(self.msg(ordinary)["urgency"], 0.05)


class SessionFYI(unittest.TestCase):
    setUp, ev, timer = Notices.setUp, Notices.ev, Notices.timer
    msg, sent, confirm = Notices.msg, Notices.sent, Notices.confirm

    def enable(self):
        self.ev("core.started", inbox_delivery=1)

    def start(self):
        Notices.start(self, legacy=True, busy=False)
        self.enable()

    def info(self, text="the report is ready", **extra):
        return self.ev("message.received", to="desk", text=text, fyi=True, **by("worker"), **extra)

    def immediate(self, *lines):
        typed = [a for a in self.actions if a["do"] == "type"]
        self.assertEqual(len(typed), 1)
        action = typed[0]
        self.assertEqual(action["session"], "desk")
        for mid in lines:
            self.assertEqual(action["text"].count(f"{mid} from "), 1)
            self.assertIn(self.msg(mid)["text"], action["text"])
            self.assertEqual(self.msg(mid)["with"], action["message"])
        self.assertNotIn("The owner sent", action["text"])
        self.assertFalse(any(t[1] == "inbox:busy" for t in reducer.pending_timers(self.st)))
        return action["message"]

    def quiet(self):
        self.assertFalse([a["do"] for a in self.actions if a["do"] in ("type", "spawn")])
        self.assertFalse([t for t in reducer.pending_timers(self.st) if t[1] == "inbox:busy"])

    def test_idle_coordinator_gets_one_service_input_in_the_receive_event_itself(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.waiting", "desk", text="another check", **by("desk"))
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text="enough for now")
        self.ev("watch.needs_owner", "desk", p=1.0, text="please decide", **OWNER)
        before = self.st["sessions"]["desk"]
        line = self.info(ts=self.events[-1]["ts"] + 63)
        carrier = self.immediate(line)
        self.assertIn(f"{line} from worker", self.actions[0]["text"])
        self.assertIn(reducer.FYI_HEAD, self.actions[0]["text"])
        self.ev("message.fyi_now", "desk", **OWNER)
        self.quiet()
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "aside")   # a free session confirms by its turn
        self.ev("turn.started", "desk", marker=carrier)
        self.assertTrue(self.st["sessions"]["desk"]["turn_service"])
        self.assertFalse(self.st["sessions"]["desk"].get("answer_to"))
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.ev("turn.result", "desk", text="noted, here is an unnecessary long confirmation")
        self.quiet()
        for key in ("waiting", "attention", "owner_out", "last_out"):
            self.assertEqual(self.st["sessions"]["desk"][key], before[key])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_busy_or_just_freed_the_note_cannot_answer_or_replace_the_active_job(self):
        for busy in (True, False):
            with self.subTest(busy=busy):
                self.setUp()
                self.start()
                job = self.ev("delegation.created", session="desk", for_session="worker", context="check", **by("worker"))
                did = "d" + job[1:]
                self.ev("turn.started", "desk", marker=job)
                line = self.info("failed")
                carrier = self.immediate(line)
                self.assertTrue(self.msg(carrier)["injected"])
                if not busy:   # the host can start the next turn on a steer rejected at the end of this one
                    self.ev("turn.result", "desk", text="")
                    self.quiet()
                self.confirm(carrier)
                self.ev("turn.started", "desk", marker=carrier)
                s = self.st["sessions"]["desk"]
                if busy:
                    self.assertEqual((s["turn_marker"], s["turn_head"], s["delegation"]), (job, job, did))
                    self.ev("turn.result", "desk", text="actual answer")
                    self.assertEqual(self.st["delegations"][did]["reply"], "actual answer")
                else:
                    self.ev("turn.result", "desk", text="noted")
                    self.assertEqual(self.st["delegations"][did]["state"], "working")
                    self.assertIn(did, s["service_held"])
                self.assertEqual(self.msg(line)["state"], "delivered")
                self.assertEqual(self.st, reducer.replay(self.events))

    def test_only_bare_acknowledgements_are_withdrawn_and_files_short_results_and_corrections_survive(self):
        self.start()
        for text in ("Thanks!", "ACK", "Noted."):
            m = self.msg(self.info(text))
            self.assertEqual((m["state"], m.get("reason"), m["text"]), ("failed", "superseded", text))
            self.quiet()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        lines = [self.info(t) for t in ("NO", "ok", "1", "?", "ERR", "Done", "Thanks, but it failed")]
        lines.append(self.info("ACK", attachments=[{"path": "/x/img.png"}]))
        lines.append(self.info("ACK", attach_failed=[{"name": "err", "reason": "timeout"}]))
        self.quiet()
        self.ev("session.compacting", "desk", on=False)
        carrier = self.immediate(*lines)
        a = next(a for a in self.actions if a["do"] == "type")
        self.assertEqual(a["attachments"], [{"path": "/x/img.png"}])
        self.assertIn("timeout", a["text"])
        self.ev("turn.started", "desk", marker=carrier)
        self.quiet()

    def test_failed_busy_write_retries_at_once_without_reusing_the_first_receipt(self):
        self.start()
        self.ev("turn.started", "desk")
        line = self.info()
        carrier = self.immediate(line)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.assertEqual(self.immediate(line), carrier)
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "aside")
        self.ev("host.done", "desk", do="type", message=carrier, attempt=2)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.quiet()

    def test_idle_writer_retries_a_failed_attempt_and_ignores_late_errors(self):
        self.start()
        line = self.info()
        carrier = self.immediate(line)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.assertEqual(self.immediate(line), carrier)
        self.assertEqual(self.msg(carrier)["attempt"], 2)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.quiet()
        self.ev("turn.started", "desk", marker=carrier)
        self.assertEqual(self.msg(line)["state"], "delivered")

    def test_compaction_ends_after_a_short_turn_and_the_note_arrives_at_once(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        line = self.info()
        self.quiet()
        self.ev("turn.result", "desk", text="done")
        self.quiet()
        self.ev("session.compacting", "desk", on=False)
        carrier = self.immediate(line)
        self.assertFalse(self.msg(carrier).get("injected"))

    def test_codex_recovers_only_unread_rows_on_restart_and_clears_the_original_badge(self):
        for read in (False, True):
            with self.subTest(read=read):
                self.setUp()
                self.start()
                self.ev("engines.set", channel="core", main="claude", allowed=["claude", "codex"])
                self.st["sessions"]["desk"]["engine"] = "codex"
                self.ev("turn.started", "desk")
                line = self.info()
                carrier = self.immediate(line)
                self.confirm(carrier)
                self.assertIn(line, self.st["sessions"]["desk"]["inserted_unread"])
                if read:
                    self.ev("turn.started", "desk", marker=carrier)
                    self.assertNotIn(line, self.st["sessions"]["desk"].get("inserted_unread", []))
                self.ev("session.exited", "desk", code=1)
                self.assertEqual(self.msg(line)["state"], "delivered" if read else "aside")
                self.ev("session.started", "desk")
                if read:
                    self.assertFalse(any(f"{line} from " in a.get("text", "") for a in self.actions))
                else:
                    resumed = self.immediate(line)
                    self.ev("turn.started", "desk", marker=resumed)
                    self.assertEqual(self.msg(line)["state"], "delivered")

    def test_only_the_same_senders_same_turn_can_repeat_an_already_read_summary_without_another_turn(self):
        self.start()
        self.ev("turn.started", "worker")
        first = self.info()
        carrier = self.immediate(first)
        self.assertEqual(self.msg(self.info()).get("merged_into"), first)
        self.ev("turn.started", "desk", marker=carrier)
        self.ev("turn.result", "desk", text="noted")
        again = self.info(ts=self.events[-1]["ts"] + 4)
        self.assertEqual(self.msg(again).get("merged_into"), first)
        self.quiet()
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        file = self.info(attachments=[{"path": "/test.log"}])
        other = self.ev("message.received", to="desk", text="the report is ready", fyi=True, **by("other"))
        self.ev("turn.result", "worker", text="finished")
        self.ev("turn.started", "worker")
        later = self.info()
        self.ev("session.compacting", "desk", on=False)
        self.immediate(file, other, later)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_equal_pending_text_under_two_owner_messages_keeps_both_contexts(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        lines = []
        for i in range(2):
            root = self.ev("message.received", to="worker", text=f"verify {i}", **OWNER)
            self.ev("turn.started", "worker", marker=root)
            line = self.info("failed")
            self.assertEqual((self.msg(line)["state"], self.msg(line)["root"]), ("aside", root))
            lines.append(line)
            self.ev("turn.result", "worker", text="finished")
        self.ev("session.compacting", "desk", on=False)
        self.immediate(*lines)

    def test_exhausted_attempts_do_not_restart_the_budget(self):
        for busy in (False, True):
            with self.subTest(busy=busy):
                self.setUp()
                self.start()
                if busy:
                    self.ev("turn.started", "desk")
                line = self.info()
                carrier = self.immediate(line)
                for attempt in range(1, 5):
                    if busy:
                        self.ev("host.error", "desk", do="type", message=carrier, attempt=attempt)
                    else:
                        self.ev("timer.fired", carrier, ts=self.msg(carrier)["deadline"], attempt=attempt)
                self.assertEqual(self.msg(carrier)["state"], "failed")
                self.quiet()
                self.ev("message.fyi_now", "desk", **OWNER)
                self.assertIn(f"{line} from worker", self.actions[0]["text"])

    def test_parked_agent_takes_a_letter_sent_during_wake_and_no_empty_note(self):
        self.start()
        self.st["sessions"]["desk"].update(state="parked", role="agent")
        line = self.info()
        self.assertEqual([a["session"] for a in self.actions if a["do"] == "spawn"], ["desk"])
        ordinary = self.ev("message.received", to="desk", text="which version?", **OWNER)
        self.ev("session.started", "desk")
        self.assertEqual(self.immediate(line), ordinary)
        self.ev("turn.started", "desk", marker=ordinary)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.ev("turn.result", "desk", text="today's")
        self.quiet()

    def test_finished_executor_does_not_echo_its_raisers_old_update_or_lose_a_neighbours_note(self):
        Notices.start(self, legacy=True, busy=False)
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.st["sessions"]["worker"].update(state="parked", role="executor", raised_by="desk")
        old = self.ev("message.received", to="worker", text="old status", fyi=True, **by("desk"))
        self.st["delegations"]["d9"] = dict(id="d9", session="worker", by="desk", state="done", message="m9",
                                             created=999, since=self.events[-1]["ts"] + 1)
        self.enable()
        self.assertEqual(self.msg(old).get("reason"), "superseded")
        self.quiet()
        line = self.ev("message.received", to="worker", text="see err.log", fyi=True, **by("other"))
        self.assertEqual((self.msg(line)["session"], self.msg(line)["to"]), ("desk", "worker"))
        carrier = self.immediate(line)
        self.assertIn("for worker", next(a["text"] for a in self.actions if a["do"] == "type"))
        self.ev("turn.started", "desk", marker=carrier)
        self.assertEqual(self.st["sessions"]["worker"]["state"], "parked")
        self.quiet()

    def test_receipts_and_owner_notes_do_not_trigger_a_turn_and_ordinary_mail_keeps_its_timer(self):
        self.start()
        owner = self.ev("message.received", to="desk", text="thanks", fyi=True, **OWNER)
        reducer.new_message(self.st, "m777", "desk", "a receipt", 1000, origin=reducer.forms.ORIGIN_CORE, fyi=True)
        self.ev("turn.started", "desk")
        self.quiet()
        line = self.info()
        carrier = self.immediate(line)
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.assertEqual([self.msg(i)["state"] for i in (owner, "m777")], ["aside", "aside"])
        letter = self.ev("message.received", to="desk", text="ordinary detail", **OWNER)
        self.assertFalse(self.sent())
        at = self.events[-1]["ts"]
        self.assertEqual(self.timer(at + 30)[0], at + 30)
        self.assertEqual(self.sent(), [letter])
        self.confirm(letter)
        self.assertEqual([self.msg(i)["state"] for i in (owner, "m777")], ["delivered", "delivered"])

    def test_manual_send_and_a_previous_carrier_survive_upgrade_without_a_second_delivery(self):
        Notices.start(self, legacy=True, busy=False)
        old = self.info()
        self.quiet()
        self.ev("message.fyi_now", "desk", **OWNER)
        (manual,) = self.sent()
        self.enable()
        self.ev("turn.started", "desk", marker=manual)
        self.assertEqual(self.msg(old)["state"], "delivered")
        self.quiet()
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_disabling_the_setting_cancels_the_unsent_wake_but_keeps_the_fyi(self):
        self.start()
        line = self.info()
        carrier = self.immediate(line)
        self.ev("session.exited", "desk", code=1)
        self.assertEqual(self.msg(carrier)["state"], "queued")
        self.ev("core.started")
        self.ev("session.started", "desk")
        self.quiet()
        self.assertEqual(self.msg(line)["state"], "aside")
        self.ev("message.fyi_now", "desk", **OWNER)
        manual, = self.sent()
        self.ev("turn.started", "desk", marker=manual)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_saved_asides_only_go_on_the_new_start_and_not_on_rollback(self):
        Notices.start(self, legacy=True, busy=False)
        old = self.info()
        ack = self.info("Thanks")
        self.quiet()
        snap = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot", "data": {"state": self.st}}
        self.st, self.events = reducer.replay([snap]), [snap]
        self.ev("core.started")
        self.quiet()
        self.enable()
        self.assertEqual(self.msg(ack).get("reason"), "superseded")
        carrier = self.immediate(old)
        self.ev("turn.started", "desk", marker=carrier)
        self.enable()
        self.quiet()
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_parked_agent_wakes_once_but_manual_sleep_or_stop_does_not(self):
        for state, stopped in (("asleep", False), ("parked", True), ("parked", False)):
            with self.subTest(state=state, stopped=stopped):
                self.setUp()
                self.start()
                self.st["sessions"]["desk"].update(state=state, stopped=stopped, role="agent")
                line = self.info()
                if stopped or state == "asleep":
                    self.quiet()
                    self.assertEqual(self.st["sessions"]["desk"]["state"], state)
                else:
                    self.assertEqual([a["session"] for a in self.actions if a["do"] == "spawn"], ["desk"])
                    self.ev("session.started", "desk")
                    self.ev("turn.started", "desk", marker=self.immediate(line))
                    self.assertEqual(self.msg(line)["state"], "delivered")
                    self.quiet()


class TaskStatus(test_minihub.Delegating):
    def test_a_tool_restart_keeps_the_open_parent_so_its_childs_reply_and_letters_arrive_in_order(self):
        self.ev("core.started", inbox_delivery=1)
        self.minihub()
        did, head = self.task()
        self.ev("turn.started", "notes", marker=head)
        self.assertIsNone(self.run_task("job"))
        self.start("job")
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": [], "server": {}}})
        self.assertIsNone(self.ev("tools.granted", "notes", tool="docs", **by("hub")))
        self.ev("turn.stopped", "notes")
        connected = f"m{self.seq}x2"
        self.ev("turn.result", "notes", text="still waiting")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("session.started", "notes")
        self.ev("turn.started", "notes", marker=connected)
        turn = self.seq
        _, report = self.executor_done("job", text="the full report")
        self.ev("message.received", to="notes", text="also checked", **by("job"))
        detail = f"m{self.seq}"
        self.actions.clear()
        self.ev("timer.fired", "inbox:busy", attempt=0, ts=self.events[-1]["ts"] + 30)
        self.assertEqual([a["message"] for a in self.actions if a["do"] == "type" and a["session"] == "notes"],
                         [report, detail])
        self.ev("turn.started", "notes", marker=report, also=[detail])
        sess = self.st["sessions"]["notes"]
        self.assertEqual((sess["turn_seq"], sess["delegation"]), (turn, did))
        self.ev("turn.result", "notes", text="combined report")
        self.assertEqual([m["text"].splitlines()[0] for m in self.to("docs") if m.get("task") == did],
                         ["combined report"])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_the_interim_status_expires_when_the_reply_arrives_and_closing_keeps_the_actual_reply(self):
        self.ev("core.started", inbox_delivery=1)
        self.minihub()
        self.ev("turn.started", "hub")
        self.ev("delegation.created", session="notes", context="report", for_session="hub", **by("hub"))
        did, mid = f"d{self.seq}", f"m{self.seq}"
        self.turn("notes", mid, "passed on", runs=["job"])
        interim = f"m{self.seq - 1}"
        self.assertEqual(self.st["messages"][interim]["state"], "aside")
        self.start("job")
        _, report = self.executor_done("job", text="prepared")
        reply = self.turn("notes", report, "the report")
        self.assertEqual(self.st["messages"][interim]["state"], "failed")
        self.assertIsNone(self.ev("delegation.done", did, **by("hub")))
        self.ev("turn.stopped", "hub")
        self.assertEqual(self.st["messages"][reply]["state"], "typing")
        self.assertEqual([a["message"] for a in self.actions if a["do"] == "type" and a["session"] == "hub"], [reply])
