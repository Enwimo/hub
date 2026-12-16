"""The core's own cards in the owner's Telegram: the card "make this folder a git repository" (core/repocard.py) and a
secret card (core/secretcard.py, spec d3701002). Both are asks of a session with the mark hubbus.kind, numbered by the
fact that opened them; the bot shows them as a form of buttons only (options_only), and a secret card says in its
question where its value can be typed: never here (Telegram does not encrypt to this machine). A secret the owner put
in from its card on the page closes the card here too."""

EVENTS = ("session.parallel_set", "session.folder", "secret.asked", "secret.saved")
KINDS = ("repo", "secret")


def core_card(st, kind, data, ev):
    """(kind, session, data) as a form event for a core card — the one this fact opened (the number meeting a folder
    that is not git, whichever came last; a secret asked) -> permission.requested; a secret put in from its card on the
    page -> permission.answered, so its buttons here go. None — no such card."""
    if kind == "secret.saved":
        card = data.get("card")
        name = card.split(":")[1] if isinstance(card, str) and card.count(":") == 2 else None
        return ("permission.answered", name, {"request_id": card, "channel": "web", "behavior": "allow",
                                              "answers": {"": "🔑 " + str(data.get("item") or "")}}) if name else None
    qid = f"q{ev.get('seq')}"
    for sname, sess in st["sessions"].items():
        for a in sess.get("asks") or []:
            if a.get("id") == qid and (a.get("hubbus") or {}).get("kind") in KINDS:
                return "permission.requested", sname, {"request_id": a["request_id"], "tool": "AskUserQuestion",
                                                       "input": a.get("input") or {}, "interactive": True}
    return None
