"""A send the phone app keeps (appsend.js, spec d3626933 §2.4): the page follows its entry in the app's outbox and takes
the outcome from it — the hub's own answer (accepted with its seq, queued, refused with its reason), "stale" after 10
minutes with no hub, "gone" when there is no entry — and removes the entry once read; outside the app nothing is asked.
Node with a fake outbox."""
import tests  # noqa: F401
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node is required for the appsend fixture")
class AppSend(unittest.TestCase):
    def js(self, body, on="true"):
        prelude = r'''
import assert from 'node:assert/strict';
import fs from 'node:fs';
let looks = 0;
const box = new Map(), dropped = [];
globalThis.__app = {appData: ON,
  outbox: async () => { looks++; return [...box.values()]; },
  drop: async (id) => { dropped.push(id); box.delete(id); return true; }};
const source = fs.readFileSync('modules/web/static/js/appsend.js', 'utf8').replace(/^import[^;]+;/gm, '');
const m = await import('data:text/javascript;base64,' + Buffer.from('const { appData, outbox, drop } = globalThis.__app;\n' + source).toString('base64'));
const entry = (cid, state, answer = '') => box.set('outbox.' + cid, {id: 'outbox.' + cid, state, answer});
// a wait that lets the app's state move on between looks (steps: what happens at each look)
const steps = (...fns) => async () => { (fns.shift() || (() => {}))(); };
'''.replace("ON", on)
        result = subprocess.run([NODE, "--input-type=module", "-e", prelude + body], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])

    def test_a_held_send_is_followed_until_the_hub_answers_and_its_entry_goes(self):
        self.js(r"""
entry('c1', 'waiting');
const got = await m.keptOutcome('c1', steps(() => entry('c1', 'waiting'), () => entry('c1', 'answered', '{"ok":true,"receipt":"accepted","seq":42}')));
assert.deepEqual(got, {receipt: 'accepted', seq: 42});
assert.equal(looks, 3);
assert.deepEqual(dropped, ['outbox.c1']);
""")

    def test_queued_refused_stale_and_gone_are_said_as_the_app_holds_them(self):
        self.js(r"""
entry('q', 'answered', '{"ok":true,"receipt":"queued"}');
assert.deepEqual(await m.keptOutcome('q'), {receipt: 'queued'});
entry('r', 'refused', '{"error":"no such session"}');
assert.deepEqual(await m.keptOutcome('r'), {receipt: 'refused', error: 'no such session'});
entry('s', 'stale');
assert.deepEqual(await m.keptOutcome('s'), {receipt: 'stale'});
// the hub asked for the sign-in again: nothing goes by itself until then — said so (a card names the sign-in), not
// followed forever
entry('p', 'paused');
assert.deepEqual(await m.keptOutcome('p'), {receipt: 'paused'});
assert.deepEqual(await m.keptOutcome('nothing'), {receipt: 'gone'});
assert.deepEqual(dropped, ['outbox.q', 'outbox.r', 'outbox.s', 'outbox.p']);
assert.equal(m.held({state: 'waiting'}) && !m.held({state: 'paused'}) && !m.held({state: 'answered'}) && !m.held(null), true);
""")

    def test_two_followers_of_one_answer_read_one_outcome(self):
        # review of the cards slice: a question's card in its session and in the hub's chat both follow one kept answer;
        # the first read "stale" and dropped the entry, the second saw "gone" and sent the stale answer anew
        self.js(r"""
entry('two', 'stale');
const [a, b] = await Promise.all([m.keptOutcome('two'), m.keptOutcome('two')]);
assert.deepEqual([a, b], [{receipt: 'stale'}, {receipt: 'stale'}]);
assert.deepEqual(dropped, ['outbox.two']);
""")

    def test_outside_the_app_nothing_is_asked(self):
        self.js(r"""
entry('c1', 'waiting');
assert.equal(await m.entryOf('c1'), null);
assert.equal(looks, 0);
""", on="false")


if __name__ == "__main__":
    unittest.main()
