"""The page's reader of the journal survives a failed read (core/tail.py Tail.run). 16.12: the page process ran out of
descriptors, one open() of the journal failed, and the reading thread ended with it — the page answered with the state
of that moment from then on: no events, no cards, a reload did not help, and nothing said so. A failed read is tried
again after a pause; while the reads fail (or none was done for a minute) /api/health and the page's snapshot say it;
a fold broken half-way is not folded twice."""
import tests  # noqa: F401 — ignore the machine's settings
import errno
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from core import journal, tail as tailmod
from core.tail import Tail

OWNER = {"channel": "web", "owner": True}
EMFILE = OSError(errno.EMFILE, "Too many open files")


def wait_for(cond, within=5.0):
    until = time.monotonic() + within
    while time.monotonic() < until:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class Retry(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tail-retry-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.j = journal.Journal(self.path)
        self.j.append("session.requested", "maps", {"cwd": "/w", "session_id": "s-maps", **OWNER})
        self.j.append("session.started", "maps", {})
        p = mock.patch.object(tailmod, "RETRY", (0.05, 0.1), create=True)
        p.start()
        self.addCleanup(p.stop)
        quiet = mock.patch("sys.stderr", io.StringIO())   # the reader says its errors there; stopped after the thread
        quiet.start()
        self.addCleanup(quiet.stop)
        self.stop = threading.Event()
        self.addCleanup(self.stop.set)

    def run_tail(self, t):
        th = threading.Thread(target=t.run, args=(self.stop,), kwargs={"every": 0.02}, daemon=True)
        th.start()
        return th

    def say(self, text):
        self.j.append("message.received", None, {"to": "maps", "text": text, **OWNER})

    def texts(self, t):
        return [m.get("text") for m in t.reader.state.get("messages", {}).values()]

    def test_a_failed_read_is_tried_again_and_the_thread_stays(self):
        t = Tail(self.path, page=False)
        real, calls = t.poll, []

        def poll():
            calls.append(1)
            if len(calls) == 2:
                raise EMFILE          # one open() of the journal failed
            return real()
        t.poll = poll
        th = self.run_tail(t)
        self.assertTrue(wait_for(lambda: len(calls) >= 4))
        self.say("tiles for the north")
        self.assertTrue(wait_for(lambda: "tiles for the north" in self.texts(t)), "the reader stopped reading")
        self.assertTrue(th.is_alive())
        self.assertEqual(t.health(), {"ok": True})
        self.assertIsNone(t.failed)

    def test_failing_reads_are_said_until_one_succeeds(self):
        t = Tail(self.path, page=False)
        real, failing = t.poll, [True]

        def poll():
            if failing[0]:
                raise EMFILE
            return real()
        t.poll = poll
        before = time.time()
        self.run_tail(t)
        self.assertTrue(wait_for(lambda: not t.health()["ok"]))
        h = t.health()
        self.assertIn("Too many open files", h["error"])
        self.assertGreaterEqual(h["since"], before - 1)
        failing[0] = False
        self.assertTrue(wait_for(lambda: t.health()["ok"]))
        self.assertIn("Too many open files", sys.stderr.getvalue())   # once, with its trace, not on every retry
        self.assertEqual(sys.stderr.getvalue().count("journal reader: OSError"), 1)

    def test_a_bug_ends_the_thread_as_before_and_is_said(self):
        # an error of the code comes back on the same event: no retry (it would fold that batch again and again)
        t = Tail(self.path, page=False)
        t.poll = mock.Mock(side_effect=KeyError("seq"))
        th = self.run_tail(t)
        th.join(5)
        self.assertFalse(th.is_alive())
        self.assertEqual(t.poll.call_count, 1)
        self.assertIn("KeyError", t.health()["error"])
        self.assertIsNone(t.core_started())       # the page that cannot read its journal is not a hub that came up

    def test_what_a_failed_read_folded_is_published_by_the_next_good_one(self):
        t = Tail(self.path)
        t.poll()
        real, broke = t._publish, []

        def publish(fed):                 # the build of the page's snapshot fails after the events were folded, and
            if fed and len(broke) < 2:    # once more on the publish after the next good read
                broke.append(1)
                raise EMFILE
            return real(fed)
        t._publish = publish
        th = self.run_tail(t)
        self.say("tiles for the south")
        self.assertTrue(wait_for(lambda: "tiles for the south" in json.dumps(t.snapshot, ensure_ascii=False)))
        self.assertEqual(len(broke), 2)
        self.assertTrue(th.is_alive())
        self.assertTrue(wait_for(lambda: t.health()["ok"]))

    def test_a_rotation_broken_half_way_reads_the_new_journal_from_its_start(self):
        t = Tail(self.path)
        t.poll()
        for i in range(3):
            self.say(f"bucket {i}")
        whole = Tail(self.path)
        whole.poll()
        journal.rotate(self.dir, whole.reader.state, keep=1, per_session=0)   # the reader goes on in the archive
        real, broke = t.reader.feed_all, []

        def half(events, **kw):           # the archive's rest, half-folded, then too many open files
            if not broke:
                broke.append(1)
                real(events[:1], **kw)
                raise EMFILE
            return real(events, **kw)
        t.reader.feed_all = half
        t.poll()
        self.assertTrue(broke)
        fresh = Tail(self.path)
        fresh.poll()
        self.assertEqual(sorted(self.texts(t)), sorted(self.texts(fresh)))
        self.assertEqual(sorted(self.texts(t)), [f"bucket {i}" for i in range(3)])

    def test_a_read_that_goes_on_for_minutes_is_stuck(self):
        t = Tail(self.path, page=False)
        t.poll()
        self.assertEqual(t.health(), {"ok": True})        # no run: a reader for one look
        t.poll_started = time.monotonic() - tailmod.STALE - 1
        self.assertEqual(t.health()["error"], "stalled")
        self.assertFalse(t.health()["ok"])

    def test_a_fold_broken_half_way_is_not_folded_twice(self):
        # the same events folded again would put the rows of the feed in twice
        t = Tail(self.path)
        t.poll()
        for i in range(4):
            self.say(f"bucket {i}")
            self.j.append("turn.started", "maps", {"marker": None, "prompt_head": "x"})
            self.j.append("turn.result", "maps", {"text": f"bucket {i} is made"})
            self.j.append("turn.stopped", "maps", {})
        real = t.reader.feed_all

        def half(events, **kw):           # half of the events folded, then an error (a file the fold reads), once
            reader.feed_all = real
            real(events[:9], **kw)
            raise EMFILE
        reader = t.reader
        reader.feed_all = half
        with self.assertRaises(OSError):
            t.poll()
        t.poll()                          # a new reader: the journal from the start
        fresh = Tail(self.path)
        fresh.poll()

        def rows(r):
            return [(it.get("kind"), it.get("text")) for it in r.timeline("maps")["items"]]
        self.assertEqual(rows(t.reader), rows(fresh.reader))
        self.assertEqual(json.dumps(t.reader.state, sort_keys=True, default=str),
                         json.dumps(fresh.reader.state, sort_keys=True, default=str))


class Said(unittest.TestCase):
    """/api/health and the page's snapshot (its ☰ light and the Settings row read `reader`)"""

    def setUp(self):
        from tests.test_pagepass import ask
        from modules.web.server import Web
        self.ask = ask
        self.cfg, self.state = tempfile.mkdtemp(prefix="tail-said-cfg-"), tempfile.mkdtemp(prefix="tail-said-")
        for d in (self.cfg, self.state):
            self.addCleanup(platforms.current.rmtree, d)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        self.web = Web(self.state)
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.web.stop.set)

    def get(self, path):
        code, _, body = self.ask(self.port, "GET", path, {"Host": f"localhost:{self.port}", "X-Hub": "1"})
        self.assertEqual(code, 200, body)
        return json.loads(body)

    def test_health_and_the_snapshot_say_a_reader_that_fails(self):
        got = self.get("/api/health")
        self.assertEqual((got["ok"], got["journal"]), (True, {"ok": True}))
        if os.path.isdir("/proc/self/fd"):
            self.assertGreater(got["fds"], 0)
        self.assertEqual(self.get("/api/snapshot")["reader"], {"ok": True})
        self.web.tail.failed, self.web.tail.failed_since = repr(EMFILE), 1000.0
        got = self.get("/api/health")
        self.assertFalse(got["ok"])
        self.assertEqual(got["journal"]["since"], 1000.0)
        self.assertIn("Too many open files", self.get("/api/snapshot")["reader"]["error"])

    def test_the_routes_of_the_table_answer_as_before(self):
        self.assertEqual(self.get("/api/signin"), {"signin": "open"})
        self.assertIsInstance(self.get("/api/secrets"), dict)
        self.assertIsInstance(self.get("/api/instances"), dict)


if __name__ == "__main__":
    unittest.main()
