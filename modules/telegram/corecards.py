"""The core's own cards in the owner's Telegram: the card "make this folder a git repository" (core/repocard.py) and a
secret card (core/secretcard.py, spec d3701002). Both are asks of a session with the mark hubbus.kind, numbered by the
fact that opened them; the bot shows them as a form of buttons only (options_only), and a secret card says in its
question where its value can be typed: never here (Telegram does not encrypt to this machine). A secret card the core
closed some other way than its button here — its value put in on the page, the same name saved on the tab, a second
session's card of that name, a stale one asked again — loses its buttons here too: after every fact of the secrets the
bot drops the buttons of the secret cards the core no longer holds."""

EVENTS = ("session.parallel_set", "session.folder", "secret.asked", "secret.saved")
KINDS = ("repo", "secret")
PREFIX = "secret:"


def core_card(bot, st, kind, data, ev):
    """(kind, session, data) as a form event for the core card this fact opened (the number meeting a folder that is not
    git, whichever came last; a secret asked) -> permission.requested; None — no card to show. A fact of the secrets also
    closes here the secret cards gone from the core (gone)."""
    if kind.startswith("secret."):
        gone(bot, st, data)
    if kind == "secret.saved":
        return None
    qid = f"q{ev.get('seq')}"
    for sname, sess in st["sessions"].items():
        for a in sess.get("asks") or []:
            if a.get("id") == qid and (a.get("hubbus") or {}).get("kind") in KINDS:
                return "permission.requested", sname, {"request_id": a["request_id"], "tool": "AskUserQuestion",
                                                       "input": a.get("input") or {}, "interactive": True}
    return None


def gone(bot, st, data):
    """The buttons of the secret cards the bot shows that the core holds no more go, with "🔑 <name>" as their line."""
    held = {a.get("request_id") for s in st["sessions"].values() for a in s.get("asks") or []}
    for ask in list((bot.st.get("asks") or {}).values()):
        rid = ask.get("request_id")
        if isinstance(rid, str) and rid.startswith(PREFIX) and not ask.get("done") and rid not in held:
            bot.close_ask(ask["session"], {"request_id": rid, "channel": "web", "behavior": "allow",
                                           "answers": {"": "🔑 " + str(data.get("item") or "")}})
