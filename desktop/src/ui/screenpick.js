"use strict";
// The screen picker (spec §3.1): draws the screens and windows the main process offers, and sends back one id. The main
// process answers only for an id it offered.
const $ = (id) => document.getElementById(id);
const grid = $("grid"), share = $("share");
let state = null;
let kind = "screen";
let chosen = null;

function cards() {
  return [...grid.querySelectorAll("[role=radio]")];
}

// no picture of a source (a window the system would not draw): its kind, drawn — never an empty box
const SVG = "http://www.w3.org/2000/svg";
const SHAPES = {
  screen: ["M3 5h18v11H3z", "M9 20h6", "M12 16v4"],
  window: ["M3 5h18v14H3z", "M3 9h18", "M6 7h.01"],
};
function glyph(kind) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "36");
  svg.setAttribute("height", "36");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "glyph");
  for (const d of SHAPES[kind] || SHAPES.window) {
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function pick(id) {
  chosen = id;
  for (const c of cards()) {
    const on = c.dataset.id === id;
    c.setAttribute("aria-checked", String(on));
    c.tabIndex = on ? 0 : -1;
  }
  share.disabled = !id;
}

function draw() {
  const all = state.sources;
  const kinds = ["screen", "window"].filter((k) => all.some((s) => s.kind === k));
  if (!kinds.includes(kind)) kind = kinds[0] || "screen";
  $("tabs").hidden = kinds.length < 2;
  for (const b of $("tabs").querySelectorAll("button")) {
    b.setAttribute("aria-pressed", String(b.dataset.kind === kind));
    b.hidden = !kinds.includes(b.dataset.kind);
  }
  grid.replaceChildren();
  for (const s of all.filter((x) => x.kind === kind)) {
    const card = document.createElement("button");
    card.type = "button";
    card.setAttribute("role", "radio");
    card.dataset.id = s.id;
    card.dataset.kind = s.kind;
    card.className = "card";
    const pic = document.createElement("span");
    pic.className = "pic";
    if (s.thumb) {
      const img = document.createElement("img");
      img.src = s.thumb;
      img.alt = "";
      pic.append(img);
    } else {
      pic.append(glyph(s.kind));
    }
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = s.name;
    card.title = s.name;   // a long title is cut in the card
    card.append(pic, name);
    card.addEventListener("click", () => pick(s.id));
    card.addEventListener("dblclick", () => { pick(s.id); go(); });
    grid.append(card);
  }
  // the one still there stays chosen; else the first of the tab (Share is then one press away)
  pick(cards().some((c) => c.dataset.id === chosen) ? chosen : cards()[0]?.dataset.id ?? null);
}

function show(v) {
  state = v;
  $("sub").textContent = $("sub").dataset.text.replace("{hub}", v.who);
  document.querySelector("main").setAttribute("aria-busy", "false");
  $("loading").hidden = true;
  $("denied").hidden = v.state !== "denied";
  $("none").hidden = v.state !== "none";
  grid.hidden = v.state !== "ready";
  share.hidden = v.state !== "ready";   // nothing to share: no button that cannot work
  $("tabs").hidden = v.state !== "ready";
  if (v.state === "ready") draw();
  if (v.state !== "ready") pick(null);
  if (v.state === "denied") $("settings").focus();
  hubApp.fit(Math.ceil(document.querySelector("main").getBoundingClientRect().height + document.querySelector("footer").getBoundingClientRect().height));   // the sheet is as tall as what it says (one screen: a short one)
}

let seq = 0;
async function load() {
  const mine = ++seq;
  let v;
  try {
    v = await hubApp.get();
  } catch {
    return;   // the sheet is closing
  }
  if (mine === seq) show(v);   // a slower, older answer does not overwrite a newer one
}

function go() {
  if (chosen) hubApp.choose(chosen);
}

for (const b of $("tabs").querySelectorAll("button")) {
  b.addEventListener("click", () => { kind = b.dataset.kind; if (state) draw(); });
}
share.addEventListener("click", go);
$("cancel").addEventListener("click", () => hubApp.cancel());
$("settings").addEventListener("click", () => hubApp.openSettings());
// back from System Settings: ask the system again (a right just given shows the screens)
window.addEventListener("focus", () => { if (state && state.state === "denied") load(); });

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault();
    hubApp.cancel();
    return;
  }
  if (e.key === "Enter" && chosen && !document.activeElement?.closest("#cancel, #settings, #tabs")) {
    e.preventDefault();
    go();
    return;
  }
  const radios = cards();
  const i = radios.findIndex((c) => c === document.activeElement);
  if (i < 0 || !["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"].includes(e.key)) return;
  e.preventDefault();
  const rtl = document.dir === "rtl";
  const cols = Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  const step = e.key === "ArrowRight" ? (rtl ? -1 : 1) : e.key === "ArrowLeft" ? (rtl ? 1 : -1) : e.key === "ArrowDown" ? cols : -cols;
  const next = radios[Math.max(0, Math.min(radios.length - 1, i + step))];
  next.focus();
  pick(next.dataset.id);
});

load();
