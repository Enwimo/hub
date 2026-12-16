"""The phone app's place in its hub (appplace.js, spec d3626933 §2.3, §2.5): the chat that was open comes back when the
window opens on no place of its own, the reading place comes back by its row's key once the feed holds that row (and
the reader's own touch wins), the feeds the page holds are kept each when it changed, and a stuck app does not hold the
page's start. Node with a fake page, feed and clock; the app's store is a map."""
import tests  # noqa: F401
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node is required for the appplace fixture")
class AppPlace(unittest.TestCase):
    def js(self, body, kept="{}", hash="", on="true", answers="true"):
        prelude = r'''
import assert from 'node:assert/strict';
import fs from 'node:fs';
let now = 1000, serial = 0;
const timers = new Map(), puts = [], on = {}, docOn = {};
globalThis.setTimeout = (fn, ms = 0) => { const id = ++serial; timers.set(id, {fn, at: now + ms}); return id; };
globalThis.clearTimeout = (id) => timers.delete(id);
Date.now = () => now;
const tick = (ms) => { const end = now + ms; for (;;) { const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0]; if (!due) break; timers.delete(due[0]); now = Math.max(now, due[1].at); due[1].fn(); } now = end; };
globalThis.location = {hash: HASH};
globalThis.history = {replaceState: (s, t, to) => { location.hash = to; }};
globalThis.addEventListener = (e, fn) => { (on[e] ||= []).push(fn); };
globalThis.removeEventListener = (e, fn) => { on[e] = (on[e] || []).filter((f) => f !== fn); };
const fire = (e) => { for (const fn of [...(on[e] || [])]) fn({}); };
// one feed of 40 rows, 50 px each, in a window of 400 px at y 100; rows can come later (the live feed)
const feed = {scrollTop: 0, scrollHeight: 2000, clientHeight: 400, isConnected: true, rows: [],
  classList: {contains: (c) => c === 'feed'}, getBoundingClientRect: () => ({top: 100}), wheels: 0};
globalThis.WheelEvent = class { constructor(type, init) { this.type = type; Object.assign(this, init); } };
// a wheel on the feed: main.js hears "the reader went up"; it reaches the document's listeners too, as in a browser
feed.dispatchEvent = (e) => { feed.wheels++; for (const fn of [...(docOn[e.type] || [])]) fn(e); };
const row = (key, i) => ({dataset: {key}, getBoundingClientRect: () => ({top: 100 + i * 50 - feed.scrollTop, bottom: 150 + i * 50 - feed.scrollTop})});
feed.querySelectorAll = () => feed.rows;
const main = {dataset: {for: 'maps'}, querySelector: () => feed, contains: (n) => n === feed};
globalThis.document = {getElementById: (id) => id === 'main' ? main : null,
  addEventListener: (e, fn) => { (docOn[e] ||= []).push(fn); }, removeEventListener: (e, fn) => { docOn[e] = (docOn[e] || []).filter((f) => f !== fn); }};
const docFire = (e, target) => { for (const fn of [...(docOn[e] || [])]) fn({target}); };
const app = new Map(Object.entries(KEPT));
globalThis.__app = {appData: ON, OWN: '',
  appLoad: (names) => ANSWERS ? Promise.resolve(Object.fromEntries([...app].filter(([k]) => names.some((n) => n.endsWith('.*') ? k.startsWith(n.slice(0, -1)) : n === k)))) : new Promise(() => {}),
  appPut: (name, text) => { puts.push([name, text]); if (text == null) app.delete(name); else app.set(name, text); }};
const source = fs.readFileSync('modules/web/static/js/appplace.js', 'utf8').replace(/^import[^;]+;/gm, '');
const load = () => import('data:text/javascript;base64,' + Buffer.from('const { appData, appLoad, appPut, OWN } = globalThis.__app;\n' + source).toString('base64'));
'''.replace("HASH", repr(hash)).replace("KEPT", kept).replace("ON", on).replace("ANSWERS", answers)
        result = subprocess.run([NODE, "--input-type=module", "-e", prelude + body], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])

    def test_the_chat_comes_back_only_when_the_window_opened_on_no_place_of_its_own(self):
        self.js(r"""
const m = await load();
assert.equal(location.hash, '#/s/maps');            // the root: the chat that was open
assert.deepEqual(puts, []);                          // the same address is not written back
location.hash = '#/s/tiles'; fire('hashchange');
location.hash = '#/s/tiles'; fire('hashchange');
assert.deepEqual(puts, [['route', '#/s/tiles']]);
assert.equal(m.bringBackChat('#/s/other/q12', '#/s/maps'), false);   // a push named its own place
assert.equal(m.bringBackChat('#/sessions', '#/s/maps'), false);       // the list is a place too
assert.equal(m.bringBackChat('', '#/settings/hubs'), false);          // only a chat comes back
assert.equal(m.bringBackChat('#/', '#/hub/office'), true);
""", kept='{"route": "#/s/maps"}')

    def test_outside_the_app_nothing_is_read_written_or_moved(self):
        self.js(r"""
const m = await load();
assert.deepEqual(m.kept, {});
assert.equal(location.hash, '');
assert.equal(m.bringBackChat('', '#/s/maps'), false);
m.saveFeeds([{name: 'maps', key: 'k', rev: 1, items: [{k: 1}]}]);
assert.deepEqual(puts, []);
assert.equal(on.hashchange, undefined);
""", kept='{"route": "#/s/maps"}', on="false")

    def test_a_stuck_app_holds_the_start_no_longer_than_wait(self):
        self.js(r"""
const p = load();
await new Promise((r) => setImmediate(r));
tick(799);
await new Promise((r) => setImmediate(r));
let done = false; p.then(() => { done = true; });
await new Promise((r) => setImmediate(r));
assert.equal(done, false);
tick(1);
const m = await p;
assert.deepEqual(m.kept, {});
assert.equal(location.hash, '');
""", kept='{"route": "#/s/maps"}', answers="false")

    def test_the_place_comes_back_by_its_row_once_the_feed_holds_it_then_the_reader_moves_it(self):
        self.js(r"""
const m = await load();
// the kept rows end before it: looked for, not guessed
feed.rows = Array.from({length: 10}, (_, i) => row('r' + i, i));
tick(500);
assert.equal(feed.scrollTop, 0);
// the feed bottom-pinned meanwhile: not the reader's — the kept place stays
feed.scrollTop = 1600; docFire('scroll', feed); tick(400);
assert.deepEqual(puts, []);
// the live rows come: r30 is put 12 px into the window, as it was
feed.scrollTop = 0;
feed.rows = Array.from({length: 40}, (_, i) => row('r' + i, i));
tick(200);
assert.equal(feed.scrollTop, 30 * 50 - 12);
assert.equal(feed.wheels, 1);                        // the feed was told the reader went up
// held while the start settles: the page pulled it down — put back
feed.scrollTop = 1600; docFire('scroll', feed); tick(200);
assert.equal(feed.scrollTop, 30 * 50 - 12);
assert.deepEqual(puts, []);
// held no longer than HOLD: where it stays is the place kept
tick(m.HOLD + 400);
const kept = JSON.parse(puts.at(-1)[1]);   // the row at the window's top edge: r29's last 12 px over r30
assert.deepEqual([kept.name, kept.key, kept.y], ['maps', 'r29', -38]);
// from now on the reader's scrolls are kept: higher up — the row and its offset; at the end — no place
feed.scrollTop = 500; docFire('scroll', feed); tick(250);
assert.deepEqual(JSON.parse(puts.at(-1)[1]), {name: 'maps', key: 'r10', y: 0, at: now});
feed.scrollTop = 1600; docFire('scroll', feed); tick(250);
assert.deepEqual(puts.at(-1), ['anchor', null]);
feed.scrollTop = 1590; docFire('scroll', feed); tick(250);
assert.equal(puts.length, 3);                        // still at the end: nothing written
""", kept='{"route": "#/s/maps", "anchor": "{\\"name\\":\\"maps\\",\\"key\\":\\"r30\\",\\"y\\":12}"}')

    def test_the_readers_touch_or_another_chat_ends_the_search_and_so_does_its_time(self):
        self.js(r"""
const m = await load();
tick(300);
for (const fn of docOn.touchstart) fn({});
feed.rows = Array.from({length: 40}, (_, i) => row('r' + i, i));
tick(300);
assert.equal(feed.scrollTop, 0);                     // their own place
feed.rows = [];
m.bringBackPlace({name: 'maps', key: 'r30', y: 0});
location.hash = '#/s/tiles'; fire('hashchange');
feed.rows = Array.from({length: 40}, (_, i) => row('r' + i, i));
tick(300);
assert.equal(feed.scrollTop, 0);
feed.rows = [];
m.bringBackPlace({name: 'maps', key: 'r30', y: 0});
tick(m.SEEK + 200);
feed.rows = Array.from({length: 40}, (_, i) => row('r' + i, i));
tick(300);
assert.equal(feed.scrollTop, 0);                     // given up: the feed stays where the page put it
""", kept='{"route": "#/s/maps", "anchor": "{\\"name\\":\\"maps\\",\\"key\\":\\"r30\\",\\"y\\":12}"}')

    def test_another_sessions_place_does_not_move_the_chat_opened(self):
        self.js(r"""
await load();
feed.rows = Array.from({length: 40}, (_, i) => row('r' + i, i));
tick(500);
assert.equal(feed.scrollTop, 0);
""", kept='{"route": "#/s/maps", "anchor": "{\\"name\\":\\"tiles\\",\\"key\\":\\"r30\\",\\"y\\":0}"}')

    def test_each_feed_is_written_when_it_changed_and_removed_when_no_longer_held(self):
        self.js(r"""
const m = await load();
const kept = m.appFeeds();
assert.deepEqual(kept.map((f) => f.name), ['maps']);
const maps = {name: 'maps', key: 'k1', epoch: 'e', rev: 4, older: false, items: [{k: 1}, {k: 2}]};
const tiles = {name: 'Tiles ' + String.fromCodePoint(0x3b1), key: 'k2', epoch: 'e', rev: 1, older: false, items: [{k: 1}]};
m.saveFeeds([maps, tiles]);
// maps: as kept, not written again; the broken value goes
assert.deepEqual(puts.map(([n, t]) => [n, t == null]), [[m.feedName(tiles.name), false], ['feeds.x', true]]);
assert.match(m.feedName(tiles.name), /^feeds\.[a-z0-9]{1,8}$/);
assert.deepEqual(JSON.parse(puts[0][1]), {...tiles, n: 1});
m.saveFeeds([{...maps, rev: 5}, tiles]);
assert.equal(puts.length, 3);
assert.equal(puts[2][0], m.feedName('maps'));
m.saveFeeds([tiles]);
// maps no longer held: removed; tiles is the latest now — its place in the order is written with it
assert.deepEqual(puts.slice(3).map(([n, t]) => [n, t && JSON.parse(t).n]), [[m.feedName(tiles.name), 0], [m.feedName('maps'), null]]);
// a feed of huge rows: its latest that fit
const huge = {name: 'big', key: 'k3', rev: 1, older: false, items: Array.from({length: 8}, (_, i) => ({k: i, t: 'x'.repeat(1024 * 1024)}))};
m.saveFeeds([tiles, huge]);
const big = JSON.parse(puts.at(-1)[1]);
assert.ok(big.items.length < 8 && big.items.length > 0 && big.older);
assert.equal(big.items.at(-1).k, 7);
""", kept='{"feeds.x": "broken", "%s": "{\\"name\\":\\"maps\\",\\"key\\":\\"k1\\",\\"epoch\\":\\"e\\",\\"rev\\":4,\\"older\\":false,\\"items\\":[{\\"k\\":1},{\\"k\\":2}],\\"n\\":0}"}'
            % self.fnv("maps"))

    def test_the_first_screen_takes_the_apps_feeds_over_the_pages_few_unless_the_page_has_a_later_one(self):
        self.js(r"""
const m = await load();
const own = [{name: 'tiles', rev: 9, items: [1]}, {name: 'maps', rev: 2, items: [1]}, {name: 'only', rev: 1, items: [1]}];
const got = m.withAppFeeds(own);
assert.deepEqual(got.map((f) => [f.name, f.items.length]), [['maps', 3], ['tiles', 1], ['only', 1]]);
""", kept='{"%s": "{\\"name\\":\\"maps\\",\\"rev\\":2,\\"items\\":[1,2,3],\\"n\\":0}", "%s": "{\\"name\\":\\"tiles\\",\\"rev\\":5,\\"items\\":[1,2],\\"n\\":1}"}'
            % (self.fnv("maps"), self.fnv("tiles")))

    def test_a_page_feed_of_another_run_is_not_replaced_by_the_apps_and_all_feeds_leave_room_for_drafts(self):
        self.js(r"""
const m = await load();
// the page server ran anew: the page's own feed (key k2) is of the snapshot it is drawn over, the app's (k1) is not
const got = m.withAppFeeds([{name: 'maps', key: 'k2', rev: 5, items: [1]}]);
assert.deepEqual(got.map((f) => [f.key, f.rev]), [['k2', 5]]);
// the same run: the later revision
assert.deepEqual(m.withAppFeeds([{name: 'maps', key: 'k1', rev: 1, items: [1]}]).map((f) => f.rev), [900]);
assert.ok(m.FEEDS * m.VALUE <= 16 * 1024 * 1024, 'the feeds together stay well under the 32 MiB of a hub');
""", kept='{"%s": "{\\"name\\":\\"maps\\",\\"key\\":\\"k1\\",\\"rev\\":900,\\"items\\":[1,2,3],\\"n\\":0}"}' % self.fnv("maps"))

    def test_feeds_late_for_the_start_cost_neither_the_chat_nor_the_place_and_are_counted_later(self):
        self.js(r"""
let release;
const feedsLater = new Promise((r) => { release = r; });
const plain = __app.appLoad;
__app.appLoad = (names) => names.includes('feeds.*') ? feedsLater : plain(names);
const p = load();
await new Promise((r) => setImmediate(r));
tick(800);
const m = await p;
assert.equal(location.hash, '#/s/maps');              // the chat came with its own small request
assert.deepEqual(m.appFeeds(), []);                    // the feeds did not: the first screen draws the page's own
release({'feeds.old': '{"name":"gone","items":[]}'});
await new Promise((r) => setImmediate(r));
m.saveFeeds([]);
assert.deepEqual(puts, [['feeds.old', null]]);         // counted once they came: no longer held, removed
""", kept='{"route": "#/s/maps"}')

    @staticmethod
    def fnv(name):
        h = 0x811c9dc5
        for b in name.encode("utf-8"):
            h = ((h ^ b) * 0x01000193) & 0xffffffff
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"
        out = ""
        while True:
            h, r = divmod(h, 36)
            out = digits[r] + out
            if not h:
                return "feeds." + out


if __name__ == "__main__":
    unittest.main()
