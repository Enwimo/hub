"""POST /api/secrets/card (spec d3701002): the owner's value for a secret card (core/secretcard.py) goes from the page
straight into the vault (modules/secrets/vault.py) — the only way a card's value travels. The fact secret.saved then
closes the card; it carries the card's number, the final sites and switch, never the value.

The order of the checks: the page's gates (the caller has passed them); a way that carries values (secretsweb.VALUES_VIA:
this machine, the tailnet, the Hub app — not Cloudflare); "Secrets" on; the card open on its session (the name comes from
the card, never from the request); the value as the vault takes it. Then one write under the vault's lock: a new name only
while it is not there (create — a rev no secret has, so vault.save refuses one that came meanwhile), a replace only of
the version the card showed (rev) and only the value and the login — the secret's sites, switch and fields are shared by
all its parts and stay the owner's on the tab. A replace with the tab's PIN set checks the PIN for this save alone: the
browser is not opened by it.

A repeat (the page did not get the answer, a second client, the server fell between the write and the fact) is told by
the card's number the vault keeps with the version (by.card): the fact is put again, nothing is written twice (the fold
drops the second fact). The body of this request is not logged, as no /api/secrets/* body is."""
import json

from core import secretcard, secretpin
from modules.secrets import vault
from modules.web import secretsweb

CREATE = "-"   # a rev no secret has: vault.save under its lock refuses the name once it is there (changed_meanwhile)


def _answer(code, out):
    return code, json.dumps(out, ensure_ascii=False)


def _open_card(web, session, rid):
    """The card rid, open on session in the page's snapshot, or None."""
    sess = next((s for s in web.tail.snapshot.get("sessions") or [] if s.get("name") == session), None)
    return next((a for a in (sess or {}).get("pending") or [] if a.get("request_id") == rid and secretcard.is_card(a)),
                None)


def _kept(web, rid):
    """(name, its metadata) of the secret whose value this card put in (by.card), or (None, None)."""
    for name, m in vault.items(web.state_dir).items():
        if (m.get("by") or {}).get("card") == rid:
            return name, m
    return None, None


def _fact(web, session, rid, name, changed, path):
    """secret.saved with the card's number and the final sites and switch (names, not values)."""
    m = vault.items(web.state_dir).get(name) or {}
    web.put("secret.saved", session, {"item": name, "changed": changed, "card": rid, "session": session,
                                      "sites": m.get("sites") or [], "commands": m.get("commands") is True, "via": path})
    return _answer(200, {"ok": True, "changed": changed})


def card(web, handler, body):
    """-> (code, body as a JSON string)."""
    from modules.secrets import engine
    path = secretsweb.via(web, handler)
    if path not in secretsweb.VALUES_VIA:
        return secretsweb.refused(web, path)
    if not engine.enabled(web.config()):
        return _answer(403, {"error": web.t("cli.secrets.off"), "key": "cli.secrets.off"})
    session, rid = body.get("session"), body.get("request_id")
    if not (isinstance(rid, str) and secretcard.CARD.match(rid) and rid.split(":")[1] == session):
        return _answer(400, {"error": web.t("web.secrets.card_gone"), "code": "gone"})
    try:
        return _save(web, handler, body, session, rid, path)
    except vault.Error as e:
        if e.key == "cli.secrets.changed_meanwhile":
            return _answer(409, {"error": web.t("web.secrets.card_changed"), "code": "changed"})
        return _answer(502 if e.key in secretsweb.BROKEN else 400, secretsweb._err(web, e))
    except OSError as e:   # the disk (full, rights): the reason's kind, never a value
        return _answer(502, {"error": web.t("cli.secrets.disk", error=type(e).__name__)})


def _save(web, handler, body, session, rid, path):
    ask = _open_card(web, session, rid)
    name, kept = _kept(web, rid)
    if kept is not None:   # this card's value is in the vault already: only the fact again
        return _fact(web, session, rid, name, [], path)
    if ask is None:
        return _answer(409, {"error": web.t("web.secrets.card_gone"), "code": "gone"})
    block = ask["input"]["questions"][0].get("secret") or {}
    name, value = ask["hubbus"]["item"], body.get("value")
    if not isinstance(value, str):
        return _answer(400, {"error": web.t("cli.secrets.bad_value", min=vault.VALUE_MIN, max=vault.VALUE_MAX)})
    login = body.get("login") if block.get("login") and body.get("login") else None
    write = {"password": value, "login": login, "by": {"who": "", "card": rid}}
    rev = body.get("rev")
    if rev is None:   # a new secret: its sites and switch as the owner left them on the card
        write.update(sites=body.get("sites"), commands=body.get("commands") is True, note=block.get("note") or None)
        return _write(web, session, rid, name, path, write, CREATE, "web.secrets.card_exists", "exists")
    if not isinstance(rev, str):
        return _answer(400, {"error": web.t("web.secrets.card_changed"), "code": "changed"})
    refused = _pin(web, body)
    # its value changed since the card was asked: the owner sees it and replaces again or not
    return refused or _write(web, session, rid, name, path, write, rev, "web.secrets.card_changed", "changed")


def _write(web, session, rid, name, path, write, rev, conflict, code):
    """One write under the vault's lock on the condition rev (CREATE — while the name is not there) and the fact; a
    condition that no longer holds — 409 with the secret's version now."""
    try:
        changed = vault.save(web.state_dir, name, rev=rev, **write)
    except vault.Error as e:
        if e.key != "cli.secrets.changed_meanwhile":
            raise
        now = vault.items(web.state_dir).get(name) or {}
        return _answer(409, {"error": web.t(conflict, name=name), "code": code, "rev": now.get("rev") or ""})
    return _fact(web, session, rid, name, changed, path)


def _pin(web, body):
    """A replace with the tab's PIN set: the PIN of this save, counted as a try on the tab is; the browser stays closed.
    None — let it through."""
    if secretpin.state() == "unset":
        return None
    if secretpin.state() == "broken":
        return _answer(403, {"error": web.t("web.secrets.pin_broken", cmd=secretsweb.command()), "code": "pin"})
    if body.get("pin") is None:
        return _answer(403, {"error": web.t("web.secrets.card_pin"), "code": "pin"})
    verdict, wait = secretpin.attempt(body.get("pin"))
    return None if verdict == "ok" else secretsweb.pin_failed(web, verdict, wait)
