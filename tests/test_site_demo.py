"""The site demo (spec d3646897, tools/site_demo.py): the hub's page on a recording of the real core, played in a browser
from a folder of plain files. Built once from this tree, served as a static host would, walked in headless Chrome:

- the page draws the recorded hub and asks nothing of any server: no request leaves the folder, none reaches /api/,
  the CSP of index.html is never violated, no JS error;
- every answer to the card plays its own recorded branch (what the agent did after that answer);
- the visitor's own text is refused in the demo's words, not swallowed;
- a file's link opens Nora's "Files" on an address of its own: the invented folders, a comment thread, a picture — all
  from the recording, nothing on the network;
- the account pool is nowhere: not in the pack, not on the page (the owner keeps it out of the demo).

A change to the page that the demo does not survive (a request the recording has no answer for, a selector of the
story) turns this red before it reaches the site."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import shutil
import tempfile
import threading
import unittest

import platforms
from modules.testchrome import chrome as testchrome
from tools import site_demo
from tools.sitedemo import clean, record, scenes

READY = bool(testchrome.find()) and bool(shutil.which("node"))
# the two hubs talk over the bus: its library is found where it is kept (never downloaded); none — the test is skipped
from tools.sitedemo import link  # noqa: E402
LIB = link.pylib()
# how long a step may wait for the page: a scene plays for a few seconds, a loaded machine stretches it (HUB_TEST_SLOW)
WAIT = int(30000 * max(1.0, float(os.environ.get("HUB_TEST_SLOW") or 1)))

# what the page did to the outside, read on the page itself: resources of other origins, anything that went to /api/ on
# the network (the player answers those without one), CSP violations (collected from the first script on, see INIT)
OUTSIDE = ("JSON.stringify({outside: performance.getEntriesByType('resource').map((e) => e.name)"
           ".filter((u) => !u.startsWith(location.origin)), api: performance.getEntriesByType('resource')"
           ".map((e) => e.name).filter((u) => u.includes('/api/')), csp: window.__csp || []})")
# the same for "Files": its server's own addresses (/api, /raw, /open) never on the network, and what its player answered
FILES_OUTSIDE = ("JSON.stringify({outside: performance.getEntriesByType('resource').map((e) => e.name)"
                 ".filter((u) => !u.startsWith(location.origin)), server: performance.getEntriesByType('resource')"
                 ".map((e) => new URL(e.name).pathname).filter((p) => /^\\/(api\\/|raw|open)/.test(p)), "
                 "csp: window.__csp || [], log: window.__demoFilesLog || []})")
# the windows of the stage: Nora's hub, Theo's phone
NORA = "document.getElementById('nora').contentWindow"
THEO = "document.getElementById('theo').contentWindow"
# both hubs at rest: no scene playing, and Theo's answer (once played) already carried on at Nora's
SETTLED = (f"!{NORA}.__demo.playing && !{THEO}.__demo.playing && "
           f"({THEO}.__demo.scene !== 'theo-card' || {NORA}.__demo.scene === 'theo-card')")
# what sticks out of the window on the right (the reason of a page wider than the screen)
WIDER = ("JSON.stringify([innerWidth, [...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect()"
         ".right > innerWidth + 1).map((e) => `${e.tagName}#${e.id}.${e.className} ${Math.round(e.getBoundingClientRect()"
         ".right)} ${e.getAttribute('style') || ''}`).slice(0, 6)])")
INIT = ("window.__csp = []; document.addEventListener('securitypolicyviolation', "
        "(e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI))")


@unittest.skipUnless(READY, f"node and headless Chrome are needed; {testchrome.INSTALL}")
@unittest.skipUnless(LIB, "the bus of the demo's hubs needs cryptography >= 47: .pylib or HUB_TEST_PYLIB")
class SiteDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix="site-demo-test-")
        site_demo.build(cls.out)
        # the folder and its "Files" on the next port, as `site_demo.py serve` shows them
        cls.srv, cls.side = site_demo.servers(cls.out, 0)
        for s in (cls.srv, cls.side):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.files = f"http://127.0.0.1:{cls.side.server_address[1]}"
        cls.work = tempfile.mkdtemp(prefix="site-demo-chrome-")
        cls.browser = record.Browser(cls.work)

    @classmethod
    def tearDownClass(cls):
        cls.browser.stop()
        cls.srv.shutdown()
        cls.side.shutdown()
        platforms.current.rmtree(cls.out)
        platforms.current.rmtree(cls.work)

    window = None   # [w, h]: the window of the steps (cdp.mjs keeps a "size" only while one run of it lasts)

    def page(self, *steps):
        got = self.browser.steps(self.base, ([{"size": self.window}] if self.window else []) + list(steps))
        return got[1:] if self.window else got

    loads = 0

    @staticmethod
    def shows(words, ms=10000):
        """A step that waits for words anywhere on the page (cdp.mjs "wait" reads <main> only, not the session list)."""
        return {"until": f"document.body.innerText.includes({json.dumps(words)})", "ms": ms}

    def open(self, where, expect="Nora's hub"):
        """A fresh load of the demo (its own address, so the same hash is a new document, not a same-page jump)."""
        SiteDemo.loads += 1
        got = self.page({"eval": "window.__before = 1"},
                        {"go": f"/?load={self.loads}{where.lstrip('/')}", "look": None, "feed": None, "init": INIT},
                        {"until": "!window.__before", "ms": WAIT}, self.shows(expect, WAIT))
        self.assertTrue(got[-1]["until"], f"the demo did not draw {expect!r}")
        return got

    def quiet(self):
        got = json.loads(self.page({"eval": OUTSIDE})[0]["eval"])
        self.assertEqual(got, {"outside": [], "api": [], "csp": []})

    def test_the_page_draws_the_recorded_hub_and_asks_nothing_outside(self):
        self.open("/#/sessions")
        self.assertTrue(self.page(self.shows("waiting for you"))[-1]["until"], "the list has no line that waits")
        self.quiet()
        self.assertEqual(self.page({"errors": 4000})[0]["errors"], [])

    def test_every_answer_to_the_card_plays_its_own_branch(self):
        said = {scenes.ANSWERS[0]: "Index is live on prod", scenes.ANSWERS[1]: "Scheduled for 03:00",
                scenes.ANSWERS[2]: "Applied on staging"}
        for label, words in said.items():
            with self.subTest(label):
                self.open("/#/s/api")
                self.page({"wait": scenes.QUESTION, "ms": WAIT}, *scenes.answer(label), {"wait": words, "ms": WAIT},
                          {"gone": "waiting for your answer", "ms": WAIT})
                for other in set(said.values()) - {words}:
                    self.assertNotIn(other, self.page({"eval": "document.body.innerText"})[0]["eval"])
                self.quiet()

    def test_the_visitors_own_text_is_refused_in_the_demos_words(self):
        self.open("/#/s/docs")
        self.page({"until": "!!document.querySelector('textarea')", "ms": 10000},
                  {"eval": "document.querySelector('textarea').focus(), 1"}, {"typed": "hello there"},
                  {"key": "Enter"})
        self.assertTrue(self.page(self.shows("This is a demo"))[-1]["until"], "no refusal in the demo's words")
        self.quiet()

    def stage(self, query=""):
        """A fresh load of the stage (/try/) with both hubs' windows ready."""
        SiteDemo.loads += 1
        # the mark on the page before: "go" returns before the next page is there (cdp.mjs)
        self.page({"eval": "window.__before = 1"},
                  {"go": f"/try/?load={self.loads}{query}", "look": None, "feed": None},
                  {"until": f"!window.__before && !!window.__tour && !!{NORA}.__demo && !!{THEO}.__demo", "ms": WAIT},
                  {"sleep": 1500})

    def test_the_tour_walks_to_its_end_on_a_wide_screen_and_a_phone_in_both_languages(self):
        # "Next" alone takes the visitor through: each step's action is done by the tour when they do not click; the
        # card's answer plays at Nora's, Theo's answer on his phone plays at his hub and lands at Nora's over the bus;
        # the end shows the install link
        for width, height in ((1440, 900), (390, 844)):
            for lang in ("en", "ru"):
                with self.subTest(width=width, lang=lang):
                    self.window = [width, height]
                    self.addCleanup(setattr, self, "window", None)
                    self.stage(f"&lang={lang}")
                    # list, card, the bus (there, then on), the phone, Nora's: six presses; a slow first load may ask one
                    # more (a press before the page answered goes nowhere), so the presses go on until the end shows
                    for _ in range(10):
                        if self.page({"eval": "!document.getElementById('end').hidden"})[-1]["eval"]:
                            break
                        self.page({"eval": "window.__tour.next(), 1"}, {"sleep": 2500}, {"until": SETTLED, "ms": WAIT})
                    # the window was the browser's own between two runs of cdp.mjs: the stage lays out anew first
                    got = self.page({"sleep": 1000},
                                    {"eval": f"JSON.stringify([{NORA}.__demo.scene, {THEO}.__demo.scene, "
                                             f"{NORA}.__demo.log.some((r) => r[1] === '/api/answer'), "
                                             "document.documentElement.scrollWidth])"},
                                    {"eval": WIDER},
                                    {"eval": "!document.getElementById('end').hidden && "
                                             "document.getElementById('end-install').href"})
                    nora, theo, answered, scroll = json.loads(got[1]["eval"])
                    self.assertEqual((nora, theo, answered), ("restart", "theo-card", True))
                    self.assertLessEqual(scroll, width, got[2]["eval"])
                    self.assertEqual(got[-1]["eval"], "https://github.com/icons8/hub#quick-start")

    def test_a_voice_task_survives_the_hubs_restart_once(self):
        # the microphone gives silence, the player the story's words; the restart drops the stream, the page connects
        # again, docs finishes, and the voice message is in its feed once
        self.stage()
        for _ in range(14):
            if self.page({"eval": "window.__tour.step"})[-1]["eval"] >= 6:
                break
            self.page({"eval": "window.__tour.next(), 1"}, {"sleep": 2500}, {"until": SETTLED, "ms": WAIT})
        got = self.page({"eval": f"JSON.stringify({NORA}.__demo.log.filter((r) => /api.(voice|send)/.test(r[1])))"},
                        {"eval": "window.__tour.next(), 1"}, {"sleep": 1200},
                        {"eval": f"{NORA}.document.body.innerText.includes('Connecting')"},
                        {"until": f"{NORA}.__demo.scene === 'restart' && !{NORA}.__demo.playing", "ms": WAIT},
                        {"sleep": 1500},
                        {"eval": f"{NORA}.document.querySelector('main').innerText"})
        self.assertEqual([r[:2] for r in json.loads(got[0]["eval"])], [["POST", "/api/voice"], ["POST", "/api/send"]])
        self.assertTrue(got[3]["eval"], "the page did not lose its hub during the restart")
        feed = got[-1]["eval"]
        self.assertEqual(feed.count(scenes.VOICE_TEXT), 1, feed[-800:])
        self.assertIn("credited to Theo's studio", feed)

    def test_theos_other_answer_lands_at_noras_in_its_own_words(self):
        # the visitor taps on Theo's phone without the tour: his hub plays that branch, Nora's hub its own of it
        self.stage()
        self.page({"eval": "document.getElementById('skip').click(), 1"},
                  {"until": f"!!{THEO}.document.querySelector('form.ask-card label.opt')", "ms": WAIT},
                  {"eval": f"[...{THEO}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                           f"o.innerText.startsWith({json.dumps(scenes.THEO_ANSWERS[1])})).click(), 1"},
                  {"until": f"{NORA}.__demo.scene === 'theo-card' && !{NORA}.__demo.playing", "ms": WAIT},
                  {"eval": f"{NORA}.location.hash = '#/s/web', 1"},
                  {"until": f"{NORA}.document.body.innerText.includes('One tap to yours')", "ms": WAIT})
        got = self.page({"eval": f"{NORA}.document.body.innerText.includes('One tap to yours') && "
                                 f"!{NORA}.document.body.innerText.includes('Checkout, in one breath')"})
        self.assertTrue(got[-1]["eval"], "Nora's web did not get Theo's shorter copy")

    def test_the_phone_and_the_catalog_are_live_off_the_story(self):
        # Settings opened on the visitor's own: Nora's phone paired through hub-connect, the catalog's plugins
        self.open("/#/settings/general", expect="Nora's iPhone")
        self.open("/#/settings/plugins", expect="Available to install")
        got = self.page({"eval": "fetch('/api/marketplaces').then((r) => r.json()).then((j) => { window.__cat = "
                                 "JSON.stringify((j.entries || []).map((e) => e.name)); }), 1"},
                        {"until": "!!window.__cat", "ms": WAIT}, {"eval": "window.__cat"})
        self.assertEqual(json.loads(got[-1]["eval"]), ["standup", "pr-radar", "warm-paper"])
        self.quiet()

    def files_page(self, url, expect):
        """A load of a page of the demo's "Files" (its own address) until it shows `expect`."""
        SiteDemo.loads += 1
        got = self.browser.steps("", [{"eval": "window.__before = 1"}, {"go": url, "look": None, "init": INIT},
                                      {"until": "!window.__before", "ms": WAIT}, self.shows(expect, WAIT),
                                      {"sleep": 1500}])
        self.assertTrue(got[-2]["until"], f"Files did not draw {expect!r} at {url}")

    def quiet_files(self):
        """Nothing of "Files" left the folder: no resource of another origin, none of its server's addresses on the
        network (/api, /raw: the player answers them, pictures included), no CSP violation, every request answered from
        the recording (a 404 the server itself gave — /api/list of a file — is recorded too)."""
        got = json.loads(self.browser.steps("", [{"eval": FILES_OUTSIDE}])[0]["eval"])
        self.assertEqual({k: got[k] for k in ("outside", "server", "csp")}, {"outside": [], "server": [], "csp": []})
        self.assertEqual([r for r in got["log"] if not r[3]], [], got["log"])
        return got

    def test_files_open_from_the_feed_with_the_comment_and_ask_nothing_outside(self):
        # a path in docs's message is a link into Nora's "Files", on the folder's next port; there: the invented
        # folders, the launch plan with the owner's comment and docs's answer, a picture from the recording
        self.open("/#/s/docs", expect="plans/checkout-launch.md")
        link = self.page({"until": "!![...document.querySelectorAll('main a[href]')].find((a) => "
                                   "a.textContent.includes('plans/checkout-launch.md'))", "ms": WAIT},
                         {"eval": "[...document.querySelectorAll('main a[href]')].find((a) => "
                                  "a.textContent.includes('plans/checkout-launch.md')).href"})[-1]["eval"]
        self.assertTrue(link.startswith(self.files + "/"), link)
        comment = scenes.FILES[scenes.NORA]
        self.files_page(link, comment["reply"])
        text = self.browser.steps("", [{"eval": "document.body.innerText"}])[0]["eval"]
        for words in ("Launch plan", comment["comment"]["text"], "docs"):
            self.assertIn(words, text)
        self.quiet_files()
        # a step's file by its absolute path (/open), the roots, a picture
        self.files_page(f"{self.files}/open?path=%2Fwork%2Fshop-web%2Fsrc%2Fcheckout%2FSummary.tsx&session=web&hl=en",
                        "useCart")
        self.files_page(f"{self.files}/#/", "shop-api")
        self.files_page(f"{self.files}/#/docs/plans/checkout-flow.svg", "checkout-flow.svg")
        got = self.browser.steps("", [{"until": "[...document.images].some((i) => i.src.startsWith('data:image/svg') "
                                                "&& i.naturalWidth > 0)", "ms": WAIT}])
        self.assertTrue(got[0]["until"], "the picture of the recording is not shown")
        self.quiet_files()
        # the Russian hub page's link (its player adds hl before the hash) opens "Files" in Russian
        self.files_page(f"{self.files}/?hl=ru#/docs/CHANGELOG.md", "New checkout")
        self.assertEqual(self.browser.steps("", [{"eval": "location.pathname + document.documentElement.lang"}])[0]
                         ["eval"], "/ru/ru")
        with open(os.path.join(self.out, "files", "demo", "files-en.js"), encoding="utf-8") as f:
            self.assertIsNone(clean.POOL.search(f.read()))

    def test_the_account_pool_is_nowhere(self):
        with open(os.path.join(self.out, "demo", "pack-nora-en.js"), encoding="utf-8") as f:
            pack = f.read()
        self.assertIsNone(clean.POOL.search(pack))
        self.open("/#/settings/accounts", expect="Claude Code")
        text = self.page({"sleep": 1500}, {"eval": "document.body.innerText"})[-1]["eval"]
        self.assertIsNone(clean.POOL.search(text), text[:500])


if __name__ == "__main__":
    unittest.main()
