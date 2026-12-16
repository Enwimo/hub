// The stage of the site demo (spec d3646897 §3.6, the owner's decision of 16.12: no tour, as openbot.run): Nora's hub in
// a large window, Theo's hub in the Hub app on his phone beside it on a wide screen; on a phone only Nora's. The visitor
// goes where they like; the stage only carries the story between the two hubs (each frame plays its own recording,
// window.__demo): Nora asked Theo for a shorter headline — his phone gets the card; Theo answered — Nora's hub gets the
// answer over the bus. Theo answers by himself a few seconds after his card shows, unless the visitor taps it first
// (on a phone the visitor does not see his window at all). Nothing is sent anywhere; the stage counts nothing.
(() => {
  "use strict";
  // the words: the sitedemo.* keys of the hub's catalogs (i18n/<lang>.json), put by the build into /demo/stage-text.js;
  // a language the build has no page for, or a key not translated yet, falls back to English
  const TEXT = window.__stageText || {};
  const asked = new URLSearchParams(location.search).get("lang") || "en";
  const LANG = TEXT[asked] && TEXT[asked].pages ? asked : "en";
  const t = (key, v = {}) => (TEXT[LANG]?.[key] ?? TEXT.en?.[key] ?? key).replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
  const $ = (id) => document.getElementById(id);

  // ---- the windows: Nora's hub on a computer (large: it is the demo), Theo's phone smaller beside it
  const frames = { nora: $("nora"), theo: $("theo") };
  const SIZE = { nora: [1120, 860], theo: [390, 800] };
  const PHONE = 0.72;   // the phone's scale against Nora's window
  const SBAR = 44;      // the phone's status bar over the page (the camera's place)
  const BAR = 34;       // the window's title bar
  const doc = (f) => { try { return frames[f].contentDocument; } catch { return null; } };
  const demo = (f) => { try { return frames[f].contentWindow.__demo || null; } catch { return null; } };
  const narrow = matchMedia("(max-width: 1099px)");

  let laidNarrow = null;
  function layout() {
    laidNarrow = narrow.matches;
    $("stage").dataset.show = narrow.matches ? "nora" : "both";
    // around the windows: the stage's padding (60 above, under Install; 32 below) and the caption under each (30)
    const AROUND = 60 + 32 + 30 + 4;
    const [nw, nh] = SIZE.nora, [pw, ph] = SIZE.theo;
    const s = Math.min(1, (innerWidth - 64 - 36 - 22 * PHONE) / (nw + pw * PHONE),
                       (innerHeight - AROUND - BAR) / nh, (innerHeight - AROUND) / ((ph + SBAR) * PHONE + 22));
    const scale = { nora: s, theo: s * PHONE };
    $("sbar").style.height = narrow.matches ? "" : `${SBAR * scale.theo}px`;
    for (const [name, f] of Object.entries(frames)) {
      const clip = f.parentElement, win = $(`win-${name}`);
      if (narrow.matches) {   // the page's own phone layout, full size: no scaling
        f.style.width = f.style.height = f.style.transform = win.style.width = clip.style.width = clip.style.height = "";
        continue;
      }
      const [w, h] = SIZE[name], k = scale[name];
      Object.assign(f.style, { width: `${w}px`, height: `${h}px`, transform: `scale(${k})` });
      clip.style.width = `${w * k}px`;
      clip.style.height = `${h * k}px`;
      win.style.width = name === "nora" ? `${w * k}px` : "";
    }
  }

  // ---- the story between the two hubs
  const AUTO_MS = { narrow: 4000, wide: 9000 };   // Theo answers by himself after this (the visitor may tap first)
  let theoAsked = 0;
  function bridge() {
    const nora = demo("nora"), theo = demo("theo");
    if (!nora || !theo) return;
    // Nora's answer to her hub's card reached Theo's hub (a shorter headline: his phone shows the card)
    if (nora.choice("card") && nora.past("card") && !nora.playing && !theo.past("card") && !theo.playing) {
      theo.play("card", nora.choice("card"));
    }
    // Theo's answer played on his hub: the same story goes on at Nora's (the copy comes over the bus)
    if (theo.past("theo-card") && !theo.playing && nora.past("card") && !nora.past("theo-card") && !nora.playing) {
      nora.play("theo-card", theo.choice("theo-card"));
    }
    // Theo's card waits on his phone: he answers by himself in a few seconds
    const card = theo.scene === "card" && !theo.playing && doc("theo")?.querySelector("form.ask-card label.opt");
    if (!card) { theoAsked = 0; return; }
    theoAsked = theoAsked || Date.now();
    if (Date.now() - theoAsked > AUTO_MS[narrow.matches ? "narrow" : "wide"]) {
      theoAsked = 0;
      card.click();
    }
  }

  function tick() {
    if (laidNarrow !== narrow.matches) layout();   // a window resized with no event (a rotated phone, an emulator)
    bridge();
    setTimeout(tick, 250);
  }

  // ---- words and links
  document.documentElement.lang = LANG;
  $("title-nora").textContent = t("sitedemo.nora");
  frames.nora.title = t("sitedemo.nora_frame");
  frames.theo.title = t("sitedemo.theo_frame");
  $("who-theo").textContent = t("sitedemo.theo");
  $("install").textContent = t("sitedemo.install");
  $("install").href = "https://github.com/icons8/hub#quick-start";
  $("github").textContent = t("sitedemo.github");
  $("github").href = "https://github.com/icons8/hub";
  // Nora's hub opens on its own feed (the list beside it on a wide screen): the copy from Theo's hub and her card;
  // Theo's phone opens where his hub's questions come
  const home = LANG === "en" ? "/" : `/${LANG}/`;
  frames.nora.src = `${home}?frame=nora#/s/hub`;
  frames.theo.src = `${home}theo/?frame=theo#/s/copy`;
  addEventListener("resize", layout);
  narrow.addEventListener("change", layout);
  frames.nora.addEventListener("load", () => {
    try {   // the version of the hub the demo was built from, under its window
      const version = frames.nora.contentWindow.__demoPack?.version;
      $("who-nora").textContent = version ? t("sitedemo.nora_built", { version }) : t("sitedemo.nora");
    } catch { /* not readable yet */ }
  });
  layout();
  tick();
  window.__stage = { frames: Object.keys(frames) };
})();
