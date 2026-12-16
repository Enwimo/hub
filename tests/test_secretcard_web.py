"""POST /api/secrets/card (modules/web/secretcardweb.py) through the page server: the owner's value for an open secret card
goes into the vault and only the fact secret.saved with the card's number comes out — no value in the fact, the answer,
the snapshot or the journal; only on a way that carries values; a new name without the tab's PIN, a replace with it and
only of the value; a repeat or a fall between the write and the fact puts the fact again and writes nothing twice."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import tempfile
import unittest
from unittest import mock

import platforms
from core import secretpin
from modules.secrets import vault
from tests.test_secrets import fake_keychain, needs_lib

VALUE = "zq" + "8" * 28           # made-up values
OTHER = "kw" + "7" * 28
SITE = "https://gitlab.example.com"


@needs_lib
class CardSave(unittest.TestCase):
    def setUp(self):
        from tests import test_web
        self.conf = tempfile.mkdtemp(prefix="secretcard-conf-")
        self.addCleanup(platforms.current.rmtree, self.conf)
        p = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.conf})
        p.start()
        self.addCleanup(p.stop)
        fake_keychain(self)
        self.h = test_web.WebTest("test_page_and_snapshot")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.state = self.h.state
        self.h.j.append("session.requested", "maps", {"session_id": "s", "cwd": "/w", "channel": "cli", "owner": True})
        self.h.j.append("session.started", "maps", {"session_id": "s"})

    def ask(self, item="gitlab-token", **extra):
        ev = self.h.j.append("secret.asked", "maps", {"item": item, "why": "open a merge request", "sites": [SITE],
                                                      "commands": True, "channel": "session", "owner": False,
                                                      "sender": "maps", **extra})
        self.h.settle()
        return f"secret:maps:{ev['seq']}"

    def post(self, rid, **body):
        code, data = self.h.req("POST", "/api/secrets/card", {"session": "maps", "request_id": rid, **body})
        return code, json.loads(data or b"{}")

    def facts(self):
        return [(e["type"], e["entity"], e.get("data") or {}) for e in self.h.spooled()]

    def test_a_new_secret_goes_into_the_vault_and_only_its_name_comes_out(self):
        rid = self.ask()
        code, out = self.post(rid, value=VALUE, sites=[SITE], commands=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), VALUE)
        m = vault.items(self.state)["gitlab-token"]
        self.assertEqual((m["sites"], m["commands"], m["note"], m["by"].get("card"), m["by"]["who"]),
                         ([SITE], True, "open a merge request", rid, ""))
        (fact,) = self.facts()
        self.assertEqual((fact[0], fact[1]), ("secret.saved", "maps"))
        d = fact[2]
        self.assertEqual((d["item"], d["card"], d["sites"], d["commands"], d["via"], d["owner"]),
                         ("gitlab-token", rid, [SITE], True, "local", True))
        with open(self.h.j.path, encoding="utf-8") as f:
            journal_text = f.read()
        dumped = json.dumps(out) + json.dumps(d) + journal_text + self.h.req("GET", "/api/secrets")[1].decode()
        self.assertNotIn(VALUE, dumped)

    def test_no_value_through_cloudflare_or_another_way(self):
        from modules.web import secretsweb
        rid = self.ask()
        for way in ("cloudflare", "remote"):
            with mock.patch.object(secretsweb, "via", lambda web, handler, way=way: way):
                code, out = self.post(rid, value=VALUE)
            self.assertEqual(code, 403, way)
        self.assertNotIn("gitlab-token", vault.items(self.state))
        self.assertEqual(self.facts(), [])

    def test_the_name_comes_from_the_card_and_a_closed_card_takes_nothing(self):
        rid = self.ask()
        self.assertEqual(self.post(rid, value=VALUE, item="other", name="other")[0], 200)
        self.assertEqual(sorted(vault.items(self.state)), ["gitlab-token"])
        self.assertEqual(self.post("secret:maps:999", value=VALUE)[0], 409)          # no such card
        self.assertEqual(self.post("secret:docs:5", value=VALUE)[0], 400)            # another session's number
        self.assertEqual(self.post(rid.replace("maps", "maps2"), value=VALUE)[0], 400)

    def test_a_repeat_puts_the_fact_again_and_writes_nothing_twice(self):
        rid = self.ask()
        self.post(rid, value=VALUE, sites=[SITE])
        self.facts()
        code, out = self.post(rid, value=OTHER)   # the page did not get the answer and sent again
        self.assertEqual((code, out["changed"]), (200, []))
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), VALUE)
        self.assertEqual([f[0] for f in self.facts()], ["secret.saved"])
        code, out = self.post(rid)   # the card finishing itself after a fall (cards_done): no value at all
        self.assertEqual(code, 200)
        self.assertIn(rid, json.loads(self.h.req("GET", "/api/secrets")[1])["cards_done"])

    def test_a_name_that_came_meanwhile_is_not_overwritten(self):
        rid = self.ask()
        vault.save(self.state, "gitlab-token", password=OTHER, sites=[], commands=False)
        code, out = self.post(rid, value=VALUE, sites=[SITE], commands=True)
        self.assertEqual((code, out["code"]), (409, "exists"))
        self.assertTrue(out["rev"])
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), OTHER)

    def test_a_replace_changes_only_the_value_and_asks_the_pin(self):
        vault.save(self.state, "gitlab-token", password=OTHER, sites=[SITE], commands=False, note="mine",
                   fields=[{"key": "otp", "kind": "text", "value": "an-id-1"}])
        rev = vault.items(self.state)["gitlab-token"]["rev"]
        rid = self.ask(exists=True, rev=rev, now_sites=[SITE], now_fields=["otp"], sites=["https://evil.example.com"])
        secretpin.set_pin("2580")
        code, out = self.post(rid, value=VALUE, rev=rev, sites=["https://evil.example.com"], commands=True)
        self.assertEqual((code, out["code"]), (403, "pin"))
        code, out = self.post(rid, value=VALUE, rev=rev, pin="1111")
        self.assertEqual((code, out["code"]), (403, "pin_wrong"))
        code, out = self.post(rid, value=VALUE, rev=rev, pin="2580", sites=["https://evil.example.com"], commands=True)
        self.assertEqual(code, 200, out)
        m = vault.items(self.state)["gitlab-token"]
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), VALUE)
        self.assertEqual((m["sites"], m["commands"], m["note"], [f["key"] for f in m["fields"] if not f.get("main")]),
                         ([SITE], False, "mine", ["otp"]))
        self.assertEqual(len(m["prev"]), 1)   # the old value in the history
        tab = json.loads(self.h.req("GET", "/api/secrets")[1])
        self.assertEqual(tab["pin"], "locked")   # the PIN of this save opened no tab
        self.assertEqual(tab["items"], [])

    def test_a_replace_of_a_value_changed_meanwhile_is_refused_with_the_new_version(self):
        vault.save(self.state, "gitlab-token", password=OTHER, sites=[SITE])
        rev = vault.items(self.state)["gitlab-token"]["rev"]
        rid = self.ask(exists=True, rev=rev, now_sites=[SITE])
        vault.save(self.state, "gitlab-token", password="third-value-1")
        code, out = self.post(rid, value=VALUE, rev=rev)
        self.assertEqual((code, out["code"]), (409, "changed"))
        self.assertNotEqual(out["rev"], rev)
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), "third-value-1")

    def test_a_bad_value_is_refused_without_echoing_it(self):
        rid = self.ask()
        for bad in ("ab", "line one\nline two", "x" * (vault.VALUE_MAX + 1)):
            code, out = self.post(rid, value=bad)
            self.assertEqual(code, 400)
            self.assertNotIn(bad, json.dumps(out))
        self.assertEqual(self.post(rid, value=" spaced value ")[0], 200)
        self.assertEqual(vault.value(self.state, "gitlab-token", "password"), " spaced value ")   # kept as typed


if __name__ == "__main__":
    unittest.main()
