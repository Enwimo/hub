"""The story of the site demo (spec d3646897 §3.6): Nora runs a shop and launches a new checkout; Theo's studio writes the
copy for it. Each has a hub and agents of their own. Every name, path and address here is invented.

A scene is what the visitor does on the page (`do`, steps of tests/e2e/cdp.mjs) and what the agents do after it
(`after`, events the stand records into its core). A scene with branches is recorded once per branch, each from the
same start; the player plays the branch of the answer the visitor picked."""

NORA, THEO = "nora", "theo"
TITLES = {NORA: "Nora's hub", THEO: "Theo's studio"}

AGENTS = {
    NORA: [("api", "Backend of the shop: REST API, migrations, deploys", "/work/shop-api"),
           ("web", "Storefront: React app, checkout, design system", "/work/shop-web"),
           ("infra", "Terraform, CI pipelines, on-call", "/work/infra"),
           ("docs", "Docs site and changelog", "/work/docs")],
    THEO: [("copy", "Copywriting for clients: product pages, checkout, emails", "/work/copy"),
           ("legal", "Terms, privacy and consent texts for clients", "/work/legal")],
}

QUESTION = "Run the index migration on production now?"
ANSWERS = ("Yes, now", "Tonight at 03:00", "No, staging first")


def config(hub):
    """hub.json of a stand: its title only; everything else as a fresh install has it."""
    return {"title": TITLES[hub]}


def _session(name, about, cwd, role="agent"):
    return [("session.requested", name, {"session_id": f"s-{name}", "cwd": cwd, "role": role, "about": about,
                                          "channel": "core", "owner": True}),
            ("session.started", name, {"session_id": f"s-{name}"}),
            ("session.info", name, {"model": "claude-opus-5-5", "effort": "high", "mode": "bypassPermissions"}),
            ("session.folder", name, {"channel": "core", "git": "ok", "dirty": 0})]


def _hub_session():
    return [("session.requested", "hub", {"session_id": "s-hub", "cwd": "/work/hub", "kind": "hub", "channel": "core"}),
            ("session.started", "hub", {"session_id": "s-hub"}),
            ("session.info", "hub", {"model": "claude-opus-5-5", "effort": "high", "mode": "bypassPermissions"})]


def _owner_says(to, text, channel="web"):
    return ("message.received", None, {"to": to, "channel": channel, "owner": True, "text": text})


def _hub_says(to, text):
    return ("message.received", None, {"to": to, "channel": "session", "owner": False, "sender": "hub", "text": text})


def _gist(name, text):
    """What a session says it is doing now (`hub gist`): said by the session itself."""
    return ("session.gist", name, {"text": text, "channel": "session", "sender": name})


def _turn(name, head, steps):
    """A turn of a session: its start on the next message the session has not taken (the stand names it, as a real
    session's hook does), tools, words and its result."""
    out = [("turn.started", name, {"prompt_head": head, "marker": "@next"})]
    for i, (kind, value) in enumerate(steps):
        if kind == "bash":
            out += [("turn.tool", name, {"id": f"{name}{i}", "name": "Bash", "input": {"command": value}}),
                    ("turn.tool_result", name, {"id": f"{name}{i}", "text": "ok", "error": False})]
        elif kind == "edit":
            out += [("turn.tool", name, {"id": f"{name}{i}", "name": "Edit", "input": {"file_path": value}}),
                    ("turn.tool_result", name, {"id": f"{name}{i}", "text": "ok", "error": False})]
        elif kind == "say":
            out.append(("session.said", name, {"text": value}))
        elif kind == "result":   # the feed shows what the session said; the result ends the turn with the same words
            out += [("session.said", name, {"text": value}), ("turn.result", name, {"context": 20000, "text": value})]
    return out


def seed_nora():
    ev = [("owner.settings", None, {"timezone": "UTC", "parallel": 3, "channel": "core"})]
    ev += _hub_session()
    for name, about, cwd in AGENTS[NORA]:
        ev += _session(name, about, cwd)
    ev.append(_owner_says("hub", "Launch the new checkout this week. Ask me before anything touches prod, "
                                 "and get the final copy from Theo's studio."))
    ev += _turn("hub", "Launch the new checkout this week…", [
        ("say", "On it. **web** builds the checkout, **api** checks the cart endpoints, **docs** drafts the changelog. "
                "The copy comes from Theo's studio through our hubs."),
        ("bash", 'hub send web "Build the new checkout behind a flag, mobile first"'),
        ("bash", 'hub send api "Is the cart fast enough for launch? Check p95 for the last 7 days"'),
        ("result", "Started: **web** on the checkout, **api** on the cart, **docs** on the changelog. "
                   "Nothing touches prod without your yes.")])
    ev.append(_hub_says("api", "Is the cart fast enough for launch? Check p95 for the last 7 days"))
    ev += _turn("api", "Is the cart fast enough for launch?", [
        ("bash", 'psql -c "select percentile_cont(0.95) within group (order by ms) from cart_timing"'),
        ("result", "`GET /cart` p95 is **212 ms**, fine. One slow query on `/cart/shipping` (640 ms): an index fixes "
                   "it. Asking before I touch prod.")])
    ev.append(("permission.requested", "api", {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True, "input": {
        "questions": [{"question": QUESTION, "header": "Prod", "options": [
            {"label": ANSWERS[0], "description": "Takes ~2 s, no downtime"}, {"label": ANSWERS[1]},
            {"label": ANSWERS[2]}]}]}}))
    ev.append(_hub_says("web", "Build the new checkout behind a flag, mobile first"))
    ev += _turn("web", "Build the new checkout behind a flag…", [
        ("edit", "/work/shop-web/src/checkout/Summary.tsx"), ("edit", "/work/shop-web/src/checkout/Address.tsx"),
        ("say", "Checkout is ready behind the `new_checkout` flag. Waiting for the final copy from Theo's studio.")])
    ev.append(_owner_says("infra", "Rotate the staging certificates"))
    ev += _turn("infra", "Rotate the staging certificates", [("bash", "terraform plan -target=module.staging_certs")])
    ev.append(_owner_says("docs", "Draft the changelog for the new checkout"))
    ev += _turn("docs", "Draft the changelog for the new checkout", [
        ("edit", "/work/docs/CHANGELOG.md"),
        ("result", "Changelog drafted in `CHANGELOG.md`: 6 entries, the new checkout at the top. The launch plan is in "
                   "`plans/checkout-launch.md`. I'll add the final copy when it lands.")])
    ev += [_gist("web", "Checkout ready, waiting for the copy"), _gist("infra", "Rotating staging certificates"),
           _gist("api", "Waiting for you: index migration")]
    return ev


def seed_theo():
    ev = [("owner.settings", None, {"timezone": "UTC", "parallel": 3, "channel": "core"})]
    ev += _hub_session()
    for name, about, cwd in AGENTS[THEO]:
        ev += _session(name, about, cwd)
    ev.append(_owner_says("copy", "Nora's shop launches a new checkout this week: prepare the copy for it"))
    ev += _turn("copy", "Nora's shop launches a new checkout…", [
        ("edit", "clients/nora-shop/checkout.md"),
        ("result", "Draft ready: headline, three trust lines and the button text. Waiting for their hub to ask.")])
    ev.append(_owner_says("legal", "Update the consent text for the EU clients"))
    ev += _turn("legal", "Update the consent text for the EU clients", [("edit", "templates/consent-eu.md")])
    ev.append(_gist("legal", "Updating the EU consent text"))
    return ev


def seed(hub, label):
    """The hub's story before the visitor comes, and its name (a link between hubs needs it)."""
    return [("bus.name_requested", None, {"name": TITLES[hub], "channel": "cli", "owner": True}),
            *{NORA: seed_nora, THEO: seed_theo}[hub]()]


def sessions(hub):
    """The sessions of a hub whose feeds the player serves (the liaison is the core's own: it carries the bus)."""
    return ["hub", "liaison"] + [name for name, _, _ in AGENTS[hub]]


# what api does after each answer to its card (scene 2, one recording per branch)
AFTER_CARD = {
    ANSWERS[0]: _turn("api", QUESTION, [
        ("bash", "./migrate up 0042_cart_shipping_idx --env prod"),
        ("result", "Index is live on prod: `/cart/shipping` p95 **640 → 38 ms**. No errors in the last 5 minutes.")]),
    ANSWERS[1]: _turn("api", QUESTION, [
        ("bash", 'hub schedule add --at 03:00 "./migrate up 0042_cart_shipping_idx --env prod"'),
        ("result", "Scheduled for 03:00 with a backup first. I'll report here in the morning.")]),
    ANSWERS[2]: _turn("api", QUESTION, [
        ("bash", "./migrate up 0042_cart_shipping_idx --env staging"),
        ("result", "Applied on staging: `/cart/shipping` p95 **640 → 41 ms**. Say the word for prod.")]),
}


# marks a session's row in the list (its text starts with the avatar, not the name), for a real click on it after
PICK = ("(() => { document.querySelectorAll('[data-demo-pick]').forEach((e) => e.removeAttribute('data-demo-pick'));"
        " const b = [...document.querySelectorAll('.srow')].find((r) => r.innerText.split('\\n').includes('%s'));"
        " if (b) b.dataset.demoPick = '1'; return !!b; })()")


def row(name):
    """Steps of a person's click on a session's row."""
    return [{"until": PICK % name, "ms": 10000}, {"mclick": "[data-demo-pick]"}]


# marks the option of a question card whose text starts with the answer
OPTION = ("(() => { const o = [...document.querySelectorAll('form.ask-card label.opt')]"
          ".find((e) => e.innerText.trim().startsWith(%s)); if (o) o.dataset.demoPick = '1'; return !!o; })()")


def answer(label):
    """Steps of a person's tap on an answer of the card."""
    import json
    return [{"until": OPTION % json.dumps(label), "ms": 10000}, {"mclick": "label.opt[data-demo-pick]"}]


def storage():
    """What the page's browser holds before the demo opens: the hub's "Enjoying Hub?" plates closed (they ask for a
    review of this hub, not of the demo)."""
    return {"localStorage": {"hub.star": "gone", "hub.review": "gone"}}


def triggers(hub=NORA):
    """What starts a scene in a hub's player: the page's request (method, path) whose body names the branch (and
    holds `has`, when given), or "external" — the stage starts it (the other hub's scene led to it, the visitor
    pressed "Restart the hub"; `outage`: the hub is away for a moment first); a scene not named here has no story of
    its own (its answers are served as the page asks)."""
    return {NORA: {"card": {"method": "POST", "path": "/api/answer"}, "theo-card": {"external": True},
                   "voice": {"method": "POST", "path": "/api/send", "has": VOICE_TEXT},
                   "restart": {"external": True, "outage": True}},
            THEO: {"theo-card": {"method": "POST", "path": "/api/answer"}}}[hub]


# Nora speaks a task to docs (the page sends a voice message as "🎤 voice: <words>"); then her hub restarts while docs
# works on it, and docs finishes after the restart
VOICE_TEXT = "Add the new checkout copy to the changelog and say who wrote it"
VOICE = {NORA: VOICE_TEXT}


def _voice_sent():
    """The page's own send of a voice message: the words in docs's field as the page puts them, then Enter."""
    import json
    put = ("(() => { const f = document.querySelector('main textarea'); f.value = %s; "
           "f.dispatchEvent(new Event('input', {bubbles: true})); f.focus(); return true; })()")
    return [{"until": "!!document.querySelector('main textarea')", "ms": 10000},
            {"eval": put % json.dumps(f"\U0001f3a4 voice: {VOICE_TEXT}")}, {"key": "Enter"}, {"sleep": 1500}]


# ---- the two hubs: linked by an invitation through a relay, each knows the other by the name its own core made
CONTACT = {NORA: "theo-s-studio", THEO: "nora-s-hub"}
COPY_ASK = "Please send the final copy for our new checkout: headline, trust lines, button. We ship this week."
THEO_QUESTION = "Nora's hub asks for the checkout copy. Send them this draft?"
THEO_ANSWERS = ("Send it", "Shorter headline first")
DRAFT = ("**Checkout, in one breath.** Free returns for 30 days · Pay later with no fees · Delivered by Friday. "
         "Button: *Place the order*")
SHORTER = "**One tap to yours.** Free returns · Pay later · Friday delivery. Button: *Order*"


def _to_liaison(sender, contact, text, thread=None):
    """A session's words for another hub, as `hub send liaison --to <hub>` records them."""
    return ("message.received", None, {"to": "liaison", "text": text, "bus_to": contact, "bus_to_via": "local",
                                        "channel": "session", "owner": False, "sender": sender,
                                        **({"bus_thread": thread} if thread else {})})


def _liaison_sends(contact, thread=None):
    """The liaison's turn on the newest message for it: the words go to the other hub as they are (text_from)."""
    return [("turn.started", "liaison", {"prompt_head": "a message for another hub", "marker": "@next"}),
            ("bus.send_requested", "liaison", {"contact": contact, "text_from": "@msg", **AS_LIAISON,
                                               **({"thread": thread} if thread else {})}),
            ("turn.result", "liaison", {"context": 9000, "text": "Sent."})]


# a bus command of the liaison, as `hub bus send|pass` puts it (core/liaison.from_liaison)
AS_LIAISON = {"channel": "session", "sender": "liaison"}


def _system_up():
    """The hub's own agents (Hub Developer, Agent Developer, the liaison) came up: on a stand their processes are names,
    so their start is told, as a running hub's host tells it."""
    return [("session.started", n, {"session_id": f"s-{n}"}) for n in ("hub-dev", "agent-dev", "liaison")]


def prelude():
    """Before the visitor comes: Nora's web asked Theo's studio for the copy, Theo's liaison gave it to copy, and copy
    asks Theo. Items: (hub, events) or ("inbox", hub) — wait until that hub got something over the bus."""
    return [
        (NORA, _system_up()), (THEO, _system_up()),
        (NORA, [("turn.tool", "web", {"id": "web9", "name": "Bash", "input": {
                    "command": f'hub send liaison --to "{TITLES[THEO]}" "{COPY_ASK}"'}}),
                ("turn.tool_result", "web", {"id": "web9", "text": "queued for the liaison", "error": False}),
                _to_liaison("web", CONTACT[NORA], COPY_ASK), *_liaison_sends(CONTACT[NORA])]),
        ("inbox", THEO),
        (THEO, [("turn.started", "liaison", {"prompt_head": "Nora's hub asks for the checkout copy", "marker": "@next"}),
                ("bus.pass_requested", "liaison", {"inbox": "@inbox", "session": "copy", **AS_LIAISON}),
                ("turn.result", "liaison", {"context": 9000, "text": "Passed to copy."}),
                *_turn("copy", "Nora's hub asks for the checkout copy", [
                    ("result", f"Here is the draft for Nora's checkout:\n\n{DRAFT}\n\nAsking Theo before it goes.")]),
                ("permission.requested", "copy", {"request_id": "t1", "tool": "AskUserQuestion", "interactive": True,
                                                  "input": {"questions": [{"question": THEO_QUESTION, "header": "Copy",
                                                                           "options": [{"label": THEO_ANSWERS[0], "description": "The draft as it is"},
                                                                                       {"label": THEO_ANSWERS[1]}]}]}})]),
    ]


def _theo_reply(words, note):
    """After Theo's answer: copy sends the copy back in the thread, Theo's liaison carries it, Nora's web ships it."""
    return [
        (THEO, [*_turn("copy", THEO_QUESTION, [("result", note)]),
                _to_liaison("copy", CONTACT[THEO], words, thread="@thread"), *_liaison_sends(CONTACT[THEO], "@thread")]),
        ("inbox", NORA),
        (NORA, _turn("web", "Theo's studio sent the copy", [
            ("edit", "/work/shop-web/src/checkout/copy.ts"),
            ("result", "Theo's studio sent the final copy: it is on the new checkout behind the `new_checkout` flag.")])),
    ]


AFTER_THEO = {
    THEO_ANSWERS[0]: _theo_reply(DRAFT, "Sent the draft to Nora's hub as it is."),
    THEO_ANSWERS[1]: _theo_reply(SHORTER, "Made the headline shorter and sent it to Nora's hub."),
}


def scenes():
    """The scenes of the tour in order: {id, page (whose page the visitor's steps are on), branches}; a branch is (key,
    steps on that page, what follows: [(hub, events) or ("inbox", hub)])."""
    return [
        {"id": "load", "page": NORA,
         "branches": [("", [{"go": "/#/sessions", "look": None, "feed": None}, {"wait": "api", "ms": 15000}], [])]},
        {"id": "open-api", "page": NORA, "branches": [("", [*row("api"), {"wait": QUESTION, "ms": 10000}], [])]},
        {"id": "card", "page": NORA,
         "branches": [(a, [*answer(a), {"gone": "waiting for your answer", "ms": 10000}], [(NORA, AFTER_CARD[a])])
                      for a in ANSWERS]},
        {"id": "theo-card", "page": THEO,
         "branches": [(a, [*answer(a), {"gone": "waiting for your answer", "ms": 10000}], AFTER_THEO[a])
                      for a in THEO_ANSWERS]},
        {"id": "voice", "page": NORA, "branches": [("", [*row("docs"), *_voice_sent()], [
            (NORA, [("turn.started", "docs", {"prompt_head": VOICE_TEXT, "marker": "@next"}),
                    ("turn.tool", "docs", {"id": "docs1", "name": "Edit", "input": {"file_path": "CHANGELOG.md"}})])])]},
        {"id": "restart", "page": NORA, "branches": [("", [], [
            ("restart", NORA),
            (NORA, [("turn.tool_result", "docs", {"id": "docs1", "text": "ok", "error": False}),
                    *_turn_end("docs", "The changelog has the new checkout copy, credited to Theo's studio.")])])]},
        # the settings a visitor may open on their own (no story): what the page asks there is recorded
        {"id": "settings", "page": NORA, "branches": [("", [
            *[s for tab in SETTINGS_TABS for s in ({"eval": f"location.hash = '#/settings/{tab}', 1"}, {"sleep": 3000})],
            {"eval": "location.hash = '#/sessions', 1"}, {"sleep": 1000}], [])]},
    ]


# the sections of Settings recorded for the visitor's own look: the phone paired through hub-connect is in General.
# Not "About": it names the machine the stand runs on (its system, its programs' places)
SETTINGS_TABS = ("general", "plugins", "accounts")


def _turn_end(name, text):
    """The end of a turn that is already going: its words and its result."""
    return [("session.said", name, {"text": text}), ("turn.result", name, {"context": 20000, "text": text})]


# Nora's own phone, paired with her hub through a hub-connect server (Settings → General → Phone): what the core's
# connect.json holds after a pairing; the server's address is a reserved example one, the stand never reaches it
PHONE = {NORA: {"server": "https://connect.example.com",
                "device": {"id": "d-nora-iphone", "name": "Nora's iPhone", "model": "iPhone 16", "os": "iOS 19"}}}
# a catalog of plugins the hub is connected to (Settings → Plugins): an invented one in tools/sitedemo/catalog
CATALOG = {NORA: "catalog"}


# "Files" of a hub (modules/files): its agents' folders with the invented files of tools/sitedemo/files/<hub>, and a
# thread there — the owner's comment on a line of a file, the session's answer (the same exchange is in its feed)
FILES = {NORA: {"comment": {"root": "docs", "path": "plans/checkout-launch.md", "session": "docs",
                            "quote": "the error rate stays under 0.5%",
                            "text": "Watch the share of pay-later orders too: if it jumps, hold the next step."},
                "reply": "Added to the rule: a jump of more than 5 points in pay-later orders holds the next step."}}


def comment_thread(hub):
    """Before the visitor comes: the owner's comment in "Files" and the session's turn on it. Items as prelude()."""
    got = FILES.get(hub)
    if not got:
        return []
    c = got["comment"]
    return [("comment", hub, c),
            (hub, _turn(c["session"], f"A comment on {c['path']}", [
                ("edit", f"/work/{c['root']}/{c['path']}"), ("result", got["reply"])]))]


# the first page each hub's browser opens (Theo's is his phone: the session the card is in)
OPENS = {NORA: "/#/sessions", THEO: "/#/s/copy"}
# a hub seen from the Hub app on a phone: the app's User-Agent (static/js/first-paint.js reads it)
AGENTS_UA = {THEO: ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                    "Mobile/15E148 AgentsHub/1.0 (iOS) AgentsHubSwitch/1")}
