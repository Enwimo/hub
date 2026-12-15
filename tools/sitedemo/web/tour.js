// The tour of the site demo (spec d3646897 §3.6): hints over the hub's page that plays a recording. It lives in the stage
// page (stage.html), the windows are frames of the same folder: the tour finds its targets in them and watches the
// story through each frame's player (window.__demo). Nothing is sent anywhere; the tour counts nothing.
(() => {
  "use strict";
  // the words: the sitedemo.* keys of the hub's catalogs (i18n/<lang>.json), put by the build into /demo/tour-text.js;
  // a language the build has no page for, or a key not translated yet, falls back to English
  const TEXT = window.__tourText || {};
  const asked = new URLSearchParams(location.search).get("lang") || "en";
  const LANG = TEXT[asked] && TEXT[asked].pages ? asked : "en";
  const t = (key, v = {}) => (TEXT[LANG]?.[key] ?? TEXT.en?.[key] ?? key).replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
  const $ = (id) => document.getElementById(id);

  // ---- the windows: Nora's hub on a computer, Theo's hub in the Hub app on his phone (same scale side by side)
  const frames = { nora: $("nora"), theo: $("theo") };
  const SIZE = { nora: [1280, 800], theo: [390, 800] };
  const SBAR = 44;   // the phone's status bar over the page (the camera's place)
  const doc = (f) => { try { return frames[f].contentDocument; } catch { return null; } };
  const demo = (f) => { try { return frames[f].contentWindow.__demo || null; } catch { return null; } };
  const narrow = matchMedia("(max-width: 1099px)");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");

  let laidNarrow = null;
  function layout() {
    laidNarrow = narrow.matches;
    const top = $("top").offsetHeight;
    // one scale for both windows: the computer and the phone keep their real proportion
    const s = Math.min(1, (innerWidth - 64 - 40 - 22) / (SIZE.nora[0] + SIZE.theo[0]),
                       (innerHeight - top - 90) / (SIZE.theo[1] + SBAR));
    $("sbar").style.height = narrow.matches ? "" : `${SBAR * s}px`;
    for (const [name, f] of Object.entries(frames)) {
      const clip = f.parentElement, win = $(`win-${name}`);
      if (narrow.matches) {   // the page's own phone layout, full size, one window at a time: no scaling
        f.style.width = f.style.height = f.style.transform = win.style.width = clip.style.width = clip.style.height = "";
        continue;
      }
      const [w, h] = SIZE[name];
      Object.assign(f.style, { width: `${w}px`, height: `${h}px`, transform: `scale(${s})` });
      clip.style.width = `${w * s}px`;
      clip.style.height = `${h * s}px`;
      win.style.width = name === "nora" ? `${w * s}px` : "";
    }
  }

  // which window a phone shows (a wide screen shows both)
  const showing = (name) => { $("stage").dataset.show = name; };

  // the rectangle of an element of a frame, in this page's coordinates
  function rectOf(f, el) {
    const fr = frames[f].getBoundingClientRect(), s = fr.width / (frames[f].offsetWidth || fr.width);
    const r = el.getBoundingClientRect();
    return { left: fr.left + r.left * s, top: fr.top + r.top * s, width: r.width * s, height: r.height * s };
  }

  // ---- the steps
  const row = (d, name) => [...(d?.querySelectorAll(".srow") || [])].find((r) => r.innerText.split("\n").includes(name));
  const at_ = (name) => (d) => !!d?.defaultView.location.hash.startsWith(`#/s/${name}`);
  const open_ = (name) => (d) => { d.defaultView.location.hash = `#/s/${name}`; };
  const STEPS = [
    {
      text: "list", frame: "nora",
      target: (d) => row(d, "api"),
      done: (d) => d?.defaultView.location.hash.startsWith("#/s/api"),
      act: (d) => { d.defaultView.location.hash = "#/s/api"; },
    },
    {
      text: "card", frame: "nora",
      target: (d) => d?.querySelector("form.ask-card"),
      done: (d, p) => p?.scene === "card" && !p.playing,
      act: (d) => d.querySelector("form.ask-card label.opt")?.click(),
    },
    {   // the agents of two people's hubs: web asked Theo's studio over the bus (the thread in web's feed)
      text: "bus", frame: "nora",
      arrived: at_("web"),
      target: (d) => (at_("web")(d) ? [...d.querySelectorAll("main .row.hubth")].pop() : row(d, "web")),
      done: () => false,
      go: open_("web"),
    },
    {   // Theo answers his hub's card on his phone; his answer goes back over the bus and lands at Nora's
      text: "phone", frame: "theo",
      target: (d) => d?.querySelector("form.ask-card"),
      done: () => demo("theo")?.scene === "theo-card" && !demo("theo").playing &&
                  demo("nora")?.scene === "theo-card" && !demo("nora").playing,
      act: (d) => d.querySelector("form.ask-card label.opt")?.click(),
    },
    {
      text: "landed", frame: "nora",
      target: (d) => [...(d?.querySelectorAll("main .row") || [])].pop(),
      done: () => false,
    },
    {   // a task by voice: the microphone of docs's field (the player hears silence and gives the story's words)
      text: "voice", frame: "nora",
      arrived: at_("docs"),
      target: (d) => (at_("docs")(d) ? d.querySelector("main button.mic") || d.querySelector("main textarea") : row(d, "docs")),
      done: (d, p) => p?.scene === "voice" && !p.playing,
      go: open_("docs"),
      act: (d) => {   // a tap on the microphone (the page listens to the press, not to a click), then "stop and send"
        const w = d.defaultView, mic = d.querySelector("main button.mic");
        if (!mic) return;
        mic.dispatchEvent(new w.PointerEvent("pointerdown", { button: 0, bubbles: true, pointerId: 7 }));
        w.dispatchEvent(new w.PointerEvent("pointerup", { button: 0, bubbles: true, pointerId: 7 }));
        setTimeout(() => d.querySelector("main button.stop")?.click(), 1800);
      },
    },
    {   // the hub restarts while docs works: the stream drops, the page connects again, nothing is lost
      text: "restart", frame: "nora", button: "sitedemo.restart_now",
      target: (d) => [...(d?.querySelectorAll("main .row") || [])].pop(),
      done: (d, p) => p?.scene === "restart" && !p.playing,
      act: () => demo("nora")?.play("restart"),
    },
  ];

  // Theo's answer played on his hub: the same story goes on at Nora's (her web gets the copy over the bus)
  function bridge() {
    const theo = demo("theo"), nora = demo("nora");
    if (theo?.scene === "theo-card" && !theo.playing && nora && nora.scene !== "theo-card" && !nora.playing) {
      nora.play("theo-card", theo.choice("theo-card"));
    }
  }

  let at = 0, skipped = false, acting = false;

  function show(el, on) { el.hidden = !on; }

  function place(r) {
    const ring = $("ring"), tip = $("tip");
    show($("veil"), !!r);
    if (r) {   // the veil covers the window: the ring stands in the window's coordinates
      Object.assign(ring.style, { left: `${r.left - 6}px`, top: `${r.top - 6}px`,
                                  width: `${r.width + 12}px`, height: `${r.height + 12}px` });
    }
    if (narrow.matches) { tip.classList.add("sheet"); tip.style.left = tip.style.top = ""; return; }
    tip.classList.remove("sheet");
    const tb = tip.getBoundingClientRect();
    let top = r ? r.top - tb.height - 16 : innerHeight / 2 - tb.height / 2;
    if (r && top < 56) top = Math.min(r.top + r.height + 16, innerHeight - tb.height - 12);
    const left = r ? Math.min(Math.max(12, r.left), innerWidth - tb.width - 12) : innerWidth / 2 - tb.width / 2;
    tip.style.top = `${Math.max(12, top)}px`;
    tip.style.left = `${left}px`;
  }

  function render() {
    if (skipped) { show($("tip"), false); show($("veil"), false); return; }
    if (at >= STEPS.length) { show($("tip"), false); show($("veil"), false); show($("end"), true); return; }
    const s = STEPS[at], d = doc(s.frame);
    showing(s.frame);
    $("tip-title").textContent = t(`sitedemo.${s.text}_title`);
    $("tip-body").textContent = t(`sitedemo.${s.text}_body`);
    $("tip-step").textContent = t("sitedemo.step", { n: at + 1, all: STEPS.length + 1 });
    $("next").textContent = t(s.button || "sitedemo.next");
    show($("tip"), true);
    const el = d && s.target(d);
    place(el ? rectOf(s.frame, el) : null);
  }

  function advance() {
    at += 1;
    acting = false;
    render();
    if (at < STEPS.length) $("next").focus({ preventScroll: true });
    else $("end-install").focus({ preventScroll: true });
  }

  // a step is done when the story moved there: by the visitor's own click in the frame, or by "Next" doing it
  function tick() {
    if (laidNarrow !== narrow.matches) layout();   // a window resized with no event (a rotated phone, an emulator)
    bridge();   // with the tour or without it (skipped, or the visitor's own taps): the two hubs tell one story
    if (!skipped && at < STEPS.length) {
      const s = STEPS[at];
      if (s.done(doc(s.frame), demo(s.frame))) advance();
      else render();
    }
    setTimeout(tick, 250);
  }

  function next() {
    const s = STEPS[at];
    if (!s) return;
    const d = doc(s.frame);
    if (acting) return;   // the step's action is on its way (its scene plays): a second press does not skip it
    if (s.go && d && !s.arrived(d)) return s.go(d);   // "Next" first takes the visitor to the place, then acts there
    if (!s.act) return advance();
    if (s.act && d && !acting && !s.done(d, demo(s.frame))) {
      acting = true;
      const step = at;
      s.act(d);
      // the step ends when its scene has played (tick); a press that started nothing does not hold the tour
      setTimeout(() => { if (acting && at === step && !demo(s.frame)?.playing) advance(); }, 3000);
      return;
    }
    advance();
  }

  function restart() {
    at = 0;
    skipped = false;
    acting = false;
    show($("end"), false);
    for (const f of Object.values(frames)) f.src = f.src.replace(/([?&])r=\d+/, "") + `&r=${Date.now() % 1e6}`;
  }

  // ---- words and buttons
  document.documentElement.lang = LANG;
  $("badge").textContent = t(narrow.matches ? "sitedemo.badge_short" : "sitedemo.badge");
  $("restart").textContent = t("sitedemo.restart");
  $("skip").textContent = t("sitedemo.skip");
  $("title-nora").textContent = t("sitedemo.nora");
  frames.nora.title = t("sitedemo.nora_frame");
  frames.theo.title = t("sitedemo.theo_frame");
  $("who-theo").textContent = t("sitedemo.theo");
  // a phone opens on the session list (the page's own narrow view), a wide screen on the hub with the list beside it;
  // Theo's phone opens where his hub's question waits for him
  const home = LANG === "en" ? "/" : `/${LANG}/`;
  frames.nora.src = `${home}?frame=nora${narrow.matches ? "#/sessions" : ""}`;
  frames.theo.src = `${home}theo/?frame=theo#/s/copy`;
  $("end-title").textContent = t("sitedemo.end_title");
  $("end-body").textContent = t("sitedemo.end_body");
  $("end-tg").alt = $("end-tg-cap").textContent = t("sitedemo.telegram");
  $("end-install").textContent = t("sitedemo.install");
  $("end-install").href = "https://github.com/icons8/hub#quick-start";
  $("end-github").textContent = t("sitedemo.github");
  $("end-github").href = "https://github.com/icons8/hub";
  $("end-again").textContent = t("sitedemo.restart");
  $("next").addEventListener("click", next);
  $("skip").addEventListener("click", () => { skipped = true; render(); });
  $("restart").addEventListener("click", restart);
  $("end-again").addEventListener("click", restart);
  $("end-close").textContent = t("sitedemo.explore");   // the end does not hold the demo: the visitor goes on alone
  $("end-close").addEventListener("click", () => { show($("end"), false); skipped = true; });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("tip").hidden) { skipped = true; render(); } });
  addEventListener("resize", () => { layout(); render(); });
  narrow.addEventListener("change", () => { layout(); render(); });
  document.documentElement.classList.toggle("calm", reduce.matches);
  frames.nora.addEventListener("load", () => {
    try {   // the version of the hub the demo was built from, under its window
      const version = frames.nora.contentWindow.__demoPack?.version;
      $("who-nora").textContent = version ? t("sitedemo.nora_built", { version }) : t("sitedemo.nora");
    } catch { /* not readable yet */ }
  });
  layout();
  render();
  tick();
  window.__tour = { get step() { return at; }, get skipped() { return skipped; }, next, restart };
})();
