"""The site demo (spec d3646897, tools/site_demo.py): the hub's page on a recording of the real core, played in a browser
from a folder of plain files. Built once from this tree, served as a static host would, walked in headless Chrome:

- the page draws the recorded hub and asks nothing of any server: no request leaves the folder, none reaches /api/,
  the CSP of index.html is never violated, no JS error;
- the first screen of the stage, with no click, on a wide screen and a phone, in English and Russian: Nora's hub with
  the copy from Theo's hub and her card, the report with its table and diagram, the executors; no tour over it, the
  install link in its corner, nothing wider than the screen; Theo's phone only on the wide screen;
- every answer to the card plays its own recorded branch (what the agents did after that answer), Theo's answer on his
  phone lands at Nora's — tapped by the visitor, or by itself on a phone;
- the visitor's own text is refused in the demo's words, not swallowed — after the story's own voice message too;
- a task by voice and a restart from the link in the feed: the voice message is in docs's feed once;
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
        # Nora's hub on its own feed: the report with a table and a drawn diagram, a link to the plan in "Files", the
        # copy from Theo's hub in the thread, her card; the executors in the list
        self.open("/#/s/hub", expect=scenes.QUESTION)
        # the link comes when the page's question about the paths of the words is answered, after the diagram
        got = self.page({"until": "!!document.querySelector('main .mermaid-box svg')", "ms": WAIT},
                        {"until": "[...document.querySelectorAll('main a[href]')].some((a) => "
                                  "a.textContent.includes('checkout-launch.md'))", "ms": WAIT},
                        {"eval": "JSON.stringify([!!document.querySelector('main table'), "
                                 "!!document.querySelector('main .row.hubth'), "
                                 "[...document.querySelectorAll('main a[href]')].some((a) => "
                                 "a.textContent.includes('checkout-launch.md') && a.href.startsWith("
                                 f"{json.dumps(self.files)})), document.body.innerText])"})
        self.assertTrue(got[0]["until"], "the report's diagram is not drawn")
        table, thread, plan, text = json.loads(got[-1]["eval"])
        self.assertEqual((table, thread, plan), (True, True, True))
        for words in ("Theo approved", "Checkout, in one breath", *[e[0] for e in scenes.EXECUTORS]):
            self.assertIn(words, text)
        self.quiet()
        self.assertEqual(self.page({"errors": 4000})[0]["errors"], [])

    def test_every_answer_to_the_card_plays_its_own_branch(self):
        said = {scenes.ANSWERS[0]: "puts the copy Theo approved on the checkout",
                scenes.ANSWERS[1]: "Asked Theo's studio for a shorter headline"}
        for label, words in said.items():
            with self.subTest(label):
                self.open("/#/s/hub", expect=scenes.QUESTION)
                self.page(*scenes.answer(label), self.shows(words, WAIT), {"gone": "waiting for your answer", "ms": WAIT})
                for other in set(said.values()) - {words}:
                    self.assertNotIn(other, self.page({"eval": "document.body.innerText"})[0]["eval"])
                self.quiet()

    def own_text(self, where=""):
        """Steps of the visitor's own words in the open session's field, sent by Enter (in a frame of the stage: where)."""
        w = f"{where}." if where else ""
        return [{"until": f"!!{w}document.querySelector('main .composer textarea')", "ms": WAIT},
                {"eval": f"(() => {{ const t = {w}document.querySelector('main .composer textarea'); t.focus(); "
                         "t.value = 'hello there'; t.dispatchEvent(new Event('input', {bubbles: true})); "
                         "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()"}]

    def test_the_visitors_own_text_is_refused_in_the_demos_words(self):
        self.open("/#/s/docs")
        self.page(*self.own_text())
        self.assertTrue(self.page(self.shows("This is a demo"))[-1]["until"], "no refusal in the demo's words")
        self.quiet()

    def stage(self, query=""):
        """A fresh load of the stage (/try/) with both hubs' windows ready."""
        SiteDemo.loads += 1
        # the mark on the page before: "go" returns before the next page is there (cdp.mjs)
        got = self.page({"eval": "window.__before = 1"},
                        {"go": f"/try/?load={self.loads}{query}", "look": None, "feed": None},
                        {"until": f"!window.__before && !!window.__stage && !!{NORA}.__demo && !!{THEO}.__demo",
                         "ms": WAIT},
                        {"until": f"{NORA}.document.body.innerText.includes({json.dumps(scenes.QUESTION)})", "ms": WAIT},
                        {"sleep": 1500})
        self.assertTrue(got[-2]["until"], "Nora's hub did not show her card")

    def nora_shows(self, words):
        return {"until": f"{NORA}.document.body.innerText.includes({json.dumps(words)})", "ms": WAIT}

    def nora_answers(self, label):
        """The visitor's tap on an answer of Nora's card, in her window."""
        return {"eval": f"[...{NORA}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                        f"o.innerText.trim().startsWith({json.dumps(label)})).click(), 1"}

    def test_the_first_screen_on_a_wide_screen_and_a_phone_in_both_languages(self):
        # no click: Nora's hub with the copy from Theo's hub and her card, the report; no tour over it, the install link
        # in the corner, nothing wider than the screen; Theo's phone beside it only on the wide screen
        for width, height in ((1440, 900), (390, 844)):
            for lang in ("en", "ru"):
                with self.subTest(width=width, lang=lang):
                    self.window = [width, height]
                    self.addCleanup(setattr, self, "window", None)
                    self.stage(f"&lang={lang}")
                    # the window was the browser's own between two runs of cdp.mjs: the stage lays out anew first
                    got = self.page({"sleep": 1000},
                                    {"eval": "JSON.stringify([document.documentElement.scrollHeight, "
                                             "document.documentElement.scrollWidth, "
                                             "document.getElementById('install').href, "
                                             "!!document.querySelector('#tip, #veil, #end, #skip, #next'), "
                                             "getComputedStyle(document.getElementById('win-theo')).display, "
                                             f"{NORA}.document.querySelector('main').innerText, "
                                             f"{NORA}.document.documentElement.className, "
                                             f"{NORA}.document.documentElement.lang])"},
                                    {"eval": WIDER})
                    tall, scroll, install, tour, theo, feed, look, page_lang = json.loads(got[1]["eval"])
                    self.assertLessEqual(scroll, width, got[2]["eval"])
                    self.assertLessEqual(tall, height, "the stage scrolls: the windows do not fit the screen")
                    self.assertEqual(install, "https://github.com/icons8/hub#quick-start")
                    self.assertFalse(tour, "the tour's elements are still on the stage")
                    self.assertEqual(theo == "none", width < 1100, theo)
                    self.assertIn("th-clean-dark", look)
                    self.assertEqual(page_lang, lang)
                    for words in (scenes.QUESTION, "Theo approved", "Checkout, in one breath"):
                        self.assertIn(words, feed)

    def test_a_shorter_headline_goes_to_theos_phone_and_his_answer_lands_at_noras(self):
        # Nora asks for a shorter headline: Theo's phone gets the card, the visitor taps his other answer there; his
        # hub plays that branch, Nora's hub its own of it
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        got = self.page(self.nora_answers(scenes.ANSWERS[1]),
                        {"until": f"!!{THEO}.document.querySelector('form.ask-card label.opt')", "ms": WAIT},
                        {"eval": f"{THEO}.document.body.innerText.includes({json.dumps(scenes.THEO_QUESTION)})"},
                        {"eval": f"[...{THEO}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                                 f"o.innerText.startsWith({json.dumps(scenes.THEO_ANSWERS[1])})).click(), 1"},
                        {"until": f"{NORA}.__demo.past('theo-card') && !{NORA}.__demo.playing", "ms": WAIT},
                        self.nora_shows("Theo answered with"))
        self.assertTrue(got[1]["until"], "Theo's phone did not get the card")
        self.assertTrue(got[2]["eval"], "Theo's card is not the shorter headline's")
        self.assertTrue(got[-1]["until"], "Nora's hub did not get Theo's answer")
        feed = self.page({"eval": f"{NORA}.document.querySelector('main').innerText"})[0]["eval"]
        self.assertNotIn("One tap to yours", feed)
        self.assertEqual(json.loads(self.page({"eval": f"JSON.stringify([{NORA}.__demo.choice('theo-card'), "
                                                       f"{THEO}.__demo.choice('theo-card')])"})[0]["eval"]),
                         [scenes.THEO_ANSWERS[1]] * 2)

    def test_on_a_phone_theos_answer_comes_by_itself(self):
        # Theo's window is not shown on a phone: a few seconds after his card, his answer comes to Nora's hub alone
        self.window = [390, 844]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        got = self.page(self.nora_answers(scenes.ANSWERS[1]), self.nora_shows("One tap to yours"))
        self.assertTrue(got[-1]["until"], "Theo's shorter headline did not come to Nora's hub")

    def press_mic(self, where=""):
        """The visitor's tap on the microphone of the open session's field and "stop and send" after (the page listens
        to the press, not a click; the player hears silence and gives the story's words)."""
        w = f"{where}." if where else ""
        # the field's own microphone: a card that waits has one of its own (an answer by voice)
        return [{"until": f"!!{w}document.querySelector('main .composer button.mic')", "ms": WAIT},
                {"eval": f"(() => {{ const d = {w}document, v = d.defaultView, "
                         "m = d.querySelector('main .composer button.mic'); "
                         "m.dispatchEvent(new v.PointerEvent('pointerdown', {button: 0, bubbles: true, pointerId: 7})); "
                         "v.dispatchEvent(new v.PointerEvent('pointerup', {button: 0, bubbles: true, pointerId: 7})); "
                         "return 1; })()"},
                {"until": f"!!{w}document.querySelector('main .composer button.stop')", "ms": WAIT}, {"sleep": 1500},
                {"eval": f"{w}document.querySelector('main .composer button.stop').click(), 1"}]

    def test_a_voice_task_survives_the_hubs_restart_once(self):
        # the microphone in the hub's field gives silence, the player the story's words; the hub's answer has the link
        # that restarts the hub: the stream drops, the page connects again, docs finishes, and the voice message is in
        # its feed once; the visitor's own text after it is refused (the recorded "accepted" is for those words only)
        self.stage()
        got = self.page(*self.press_mic(NORA),
                        {"until": f"{NORA}.__demo.past('voice') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"until": f"!!{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]')",
                         "ms": WAIT},
                        {"eval": f"JSON.stringify({NORA}.__demo.log.filter((r) => /api.(voice|send)/.test(r[1])))"},
                        {"eval": f"{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]').click(), 1"},
                        {"sleep": 1200},
                        {"eval": f"{NORA}.document.body.innerText.includes('Connecting')"},
                        {"until": f"{NORA}.__demo.scene === 'restart' && !{NORA}.__demo.playing", "ms": WAIT},
                        {"sleep": 1500},
                        {"eval": f"{NORA}.location.hash = '#/s/docs', 1"}, self.nora_shows("credited to Theo's studio"),
                        {"eval": f"{NORA}.document.querySelector('main').innerText"})
        self.assertEqual([r[:3] for r in json.loads(got[-9]["eval"])],
                         [["POST", "/api/voice", 200], ["POST", "/api/send", 202]])
        self.assertTrue(got[-6]["eval"], "the page did not lose its hub during the restart")
        feed = got[-1]["eval"]
        self.assertEqual(feed.count(scenes.VOICE_TEXT), 1, feed[-800:])
        got = self.page(*self.own_text(NORA),
                        {"until": f"{NORA}.__demo.log.filter((r) => r[1] === '/api/send').length >= 2", "ms": WAIT},
                        {"eval": f"JSON.stringify({NORA}.__demo.log.filter((r) => r[1] === '/api/send'))"},
                        self.nora_shows("This is a demo"))
        self.assertEqual([r[2] for r in json.loads(got[-2]["eval"])], [202, 403], got[-2]["eval"])
        self.assertTrue(got[-1]["until"], "no refusal in the demo's words after the voice message")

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
