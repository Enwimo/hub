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
        ("edit", "src/checkout/Summary.tsx"), ("edit", "src/checkout/Address.tsx"),
        ("say", "Checkout is ready behind the `new_checkout` flag. Waiting for the final copy from Theo's studio.")])
    ev.append(_owner_says("infra", "Rotate the staging certificates"))
    ev += _turn("infra", "Rotate the staging certificates", [("bash", "terraform plan -target=module.staging_certs")])
    ev.append(_owner_says("docs", "Draft the changelog for the new checkout"))
    ev += _turn("docs", "Draft the changelog for the new checkout", [
        ("result", "Changelog drafted: 6 entries, the new checkout at the top. I'll add the final copy when it lands.")])
    ev += [("session.gist", "web", {"text": "Checkout ready, waiting for the copy"}),
           ("session.gist", "infra", {"text": "Rotating staging certificates"}),
           ("session.gist", "api", {"text": "Waiting for you: index migration"})]
    return ev


def seed(hub, label):
    return {NORA: seed_nora}[hub]()


def sessions(hub):
    """The sessions of a hub whose feeds the player serves."""
    return ["hub"] + [name for name, _, _ in AGENTS[hub]]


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


def triggers():
    """What starts a scene in the player: the page's request (method, path) whose body names the branch; a scene not
    named here has no story of its own (its answers are served as the page asks)."""
    return {"card": {"method": "POST", "path": "/api/answer"}}


def scenes():
    """The scenes of the tour in order: (id, branches); a branch is (key, steps on the page, events after them)."""
    return [
        ("load", [("", [{"go": "/#/sessions", "look": None, "feed": None}, {"wait": "api", "ms": 15000}], [])]),
        ("open-api", [("", [*row("api"), {"wait": QUESTION, "ms": 10000}], [])]),
        ("card", [(a, [*answer(a), {"gone": "waiting for your answer", "ms": 10000}], AFTER_CARD[a]) for a in ANSWERS]),
    ]
