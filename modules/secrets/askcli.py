"""`hub secret ask <name> --why "…" [--site S]… [--commands] [--login]` (spec d3701002): a session lacks a key or a
password — the owner types it into a card in the session's feed, the value goes into the vault, the session gets only the
name (core/secretcard.py). This process sends no value (there is none yet): it reads the vault's metadata as `hub secret
list` does — whether the name is there, its version, sites, switch and fields — so the card can say "replace", and puts
the fact secret.asked from its session. The card's number is the fact's: q<seq>."""
import os
import uuid

from core import i18n, journal, spool
from modules.secrets import engine, vault

WAIT = 10   # s for the core's decision; not decided by then — the command again tells the number (a second card never opens)


def parse(argv):
    """{item, why, sites, commands, login} — or None when the line is not `ask` as the help has it."""
    if not argv or not vault.NAME.match(argv[0]):
        return None
    got, i = {"item": argv[0], "sites": [], "commands": False, "login": False}, 1
    while i < len(argv):
        flag = argv[i]
        if flag in ("--commands", "--login"):
            got[flag[2:]], i = True, i + 1
        elif flag == "--why" and i + 1 < len(argv) and "why" not in got:
            got["why"], i = argv[i + 1], i + 2
        elif flag == "--site" and i + 1 < len(argv):
            got["sites"].append(argv[i + 1])
            i += 2
        else:
            return None
    return got if got.get("why", "").strip() else None


def main(argv, cfg, session, state, wait=WAIT):
    """-> exit code; prints the card's number or the reason there is none."""
    got = parse(argv)
    if got is None:
        print(i18n.t("cli.secrets.ask_usage"))
        return 2
    if not session:   # the owner's terminal puts a value in itself; a plugin or a module asks nobody
        print(i18n.t("cli.secrets.ask_session"))
        return 2
    if not engine.enabled(cfg):
        print(i18n.t("cli.secrets.off"))
        return 2
    data, refusal = request(got, state)
    if refusal:
        print(refusal)
        return 2
    seq, why = put(state, session, data, wait)
    if why:
        from core import coretext
        print(i18n.t("cli.secrets.ask_refused", why=coretext.human(why)))
        return 2
    if seq is None:
        print(i18n.t("cli.secrets.ask_spooled", item=got["item"]))
        return 0
    print(i18n.t("cli.secrets.ask_open", id=f"q{seq}", item=got["item"]))
    return 0


def request(got, state):
    """(the fact's data, None) — the request with the sites as origins and what the vault holds of this name; (None, the
    refusal's text) — a site that is no address, a vault not ready (the owner's Settings → Secrets says what to do)."""
    sites = [vault.origin_of(s) for s in got["sites"]]
    if not all(sites):
        return None, i18n.t("cli.secrets.bad_site", site=got["sites"][sites.index("")][:80])
    status = vault.status(state)
    if status != "ok":
        return None, i18n.t("cli.secrets.ask_vault", state=status)
    try:
        now = vault.items(state).get(got["item"])
    except vault.Error as e:
        return None, i18n.t(e.key, **e.params)
    data = {"item": got["item"], "why": got["why"], "sites": sites, "commands": got["commands"], "login": got["login"],
            "exists": now is not None}
    if now is not None:
        data.update(rev=now.get("rev") or "", now_sites=now.get("sites") or [], now_commands=now.get("commands") is True,
                    now_fields=[f["key"] for f in now.get("fields") or [] if not f.get("main")])
    return data, None


def put(state, session, data, wait):
    """The fact secret.asked from the session, and the core's decision: (seq, None) accepted, (seq, why) rejected,
    (None, None) not decided within wait."""
    data = {**data, "channel": "session", "owner": False, "sender": session, "req": uuid.uuid4().hex[:12]}
    path = os.path.join(state, "journal.jsonl")
    start = journal.mark(path)
    spool.put(os.path.join(state, "spool"), "secret.asked", session, data, src="session")
    return journal.decided(path, data["req"], wait, start=start)
