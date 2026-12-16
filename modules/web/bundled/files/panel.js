// A chat's "Files" panel: the files of this chat — what the agent sent, wrote, named in its answers (and its executors'
// answers in its feed), and what you attached to it. Opened by the item "Files" of the chat's "More" menu (Plugin API
// 1.48, hub.addSessionAction), closed by its ×, Esc or the same item; an open panel stays open from chat to chat (the
// browser remembers it) and shows the chat's own files. A document opens in the panel itself — the embedded "Files"
// window; on a phone app, in its sheet of "Files"; a picture — in the feed's viewer.
import * as lib from "./lib.js";

const KEY = "hub.files.panel";
const GATHER_MS = 3000, GATHER_TRIES = 40;   // while the history is gathered: again every 3 s, two minutes at most
let hub = null;
const el = (...a) => hub.el(...a);
const ctxs = new Map();   // session -> the panel's ctx of its last draw (open, close, redraw)
const boxes = new Map();  // session -> its panel {root, q, data, items, file}

const isOpen = () => localStorage.getItem(KEY) === "1";
const inApp = () => document.documentElement.classList.contains("in-app");

function setOpen(name, on) {
  localStorage.setItem(KEY, on ? "1" : "0");
  const ctx = ctxs.get(name);
  if (on) ctx?.open(); else ctx?.close();
  ctx?.redraw?.();
  hub.redraw();   // the "More" menu shows the item checked or not
}

async function load(b, name) {
  const mine = (b.asked = (b.asked || 0) + 1);
  const got = await lib.load({ session: name, type: b.q.type, q: b.q.q, sort: b.q.sort });
  if (mine !== b.asked) return;
  b.data = got;
  b.items = got.items || [];
  paint(b, name);
  // the history is still being gathered (the first question of this page started it): ask again soon, while open
  const p = got.progress, more = got.building || (p && (!p.live || p.done < p.total));
  clearTimeout(b.again);
  if (more && (b.tries = (b.tries || 0) + 1) < GATHER_TRIES) b.again = setTimeout(() => b.root.isConnected && load(b, name), GATHER_MS);
}

function openFile(b, it, name) {
  if (it.kind === "image" || !it.files || inApp()) return lib.open(it, b.items, hub);
  b.file = it;   // a document: the embedded "Files" window right in the panel
  paint(b, name);
}

function fileView(b, name) {
  const wrap = el("div", "flib-pfile");
  const bar = el("div", "flib-ptop");
  const back = el("button", "flib-ib");
  back.type = "button";
  back.setAttribute("aria-label", hub.t("web.library.back"));
  back.append(hub.icon("back"));
  back.addEventListener("click", () => { b.file = null; paint(b, name); });
  const out = el("a", "flib-ib");
  out.href = lib.openInFiles(b.file, name);
  out.target = "_blank";
  out.rel = "noopener";
  out.setAttribute("aria-label", hub.t("web.library.open_in_files"));
  out.title = hub.t("web.library.open_in_files");
  out.append(hub.icon("open"));
  bar.append(back, el("span", "flib-pname", b.file.name), out);
  const frame = el("iframe", "flib-frame");
  frame.src = `${lib.openInFiles(b.file, name)}&embed=1&chrome=hub`;
  frame.title = b.file.name;
  wrap.append(bar, frame);
  return wrap;
}

// the list's frame is built once: the search field keeps its focus and text while the list under it changes
function shell(b, name) {
  const wrap = el("div", "flib-plist");
  const bar = el("div", "flib-ptop");
  const close = el("button", "flib-ib");
  close.type = "button";
  close.setAttribute("aria-label", hub.t("web.library.close"));
  close.title = hub.t("web.library.close");
  close.append(hub.icon("close"));
  close.addEventListener("click", () => setOpen(name, false));
  const count = el("span", "flib-n");
  bar.append(el("span", "flib-pname", hub.t("web.library.title")), count, close);
  const tools = el("div", "flib-ptools");
  const search = el("input", "flib-psearch");
  search.type = "search";
  search.placeholder = hub.t("web.library.search_here");
  search.setAttribute("aria-label", hub.t("web.library.search_here"));
  search.addEventListener("input", () => { b.q.q = search.value.trim(); load(b, name); });
  const sort = el("select", "flib-select");
  sort.setAttribute("aria-label", hub.t("web.library.sort"));
  const names = { new: hub.t("web.library.sort_new"), old: hub.t("web.library.sort_old"), name: hub.t("web.library.sort_name") };
  for (const k of ["new", "old", "name"]) { const o = el("option", null, names[k]); o.value = k; sort.append(o); }
  sort.addEventListener("change", () => { b.q.sort = sort.value; load(b, name); });
  tools.append(search, sort);
  const tabs = el("div"), list = el("div", "flib-list");
  const all = el("button", "flib-pall", hub.t("web.library.all_of_agent"));
  all.type = "button";
  all.addEventListener("click", () => hub.go("files", { group: "agent:" + (b.items[0]?.agent || name) }));
  wrap.append(bar, tools, tabs, list, all);
  return { wrap, count, tabs, list };
}

function fill(b, name) {
  const s = b.shell;
  s.count.textContent = b.data?.counts ? String(b.data.counts.all) : "";
  s.tabs.replaceChildren(lib.tabs(hub, b.data?.counts, b.q.type, (k) => { b.q.type = k; load(b, name); }));
  if (b.data && !b.items.length) {
    s.list.replaceChildren(el("div", "flib-empty", b.q.q ? hub.t("web.library.none_found") : hub.t("web.library.empty_chat")));
    return;
  }
  const rows = [];
  let day = null;
  for (const it of b.items) {
    const d = new Date(it.ts * 1000).toLocaleDateString(hub.locale, { day: "numeric", month: "long" });
    if (d !== day && b.q.sort !== "name") { day = d; rows.push(el("div", "flib-day", d)); }
    rows.push(lib.tile(hub, it, { list: () => b.items, row: true, agent: !!it.by && it.by !== name,
      onOpen: (x) => openFile(b, x, name) }));
  }
  s.list.replaceChildren(...rows);
}

function paint(b, name) {
  if (b.file) return b.root.replaceChildren(fileView(b, name));
  b.shell = b.shell || shell(b, name);
  if (b.root.firstChild !== b.shell.wrap) b.root.replaceChildren(b.shell.wrap);
  fill(b, name);
}

function render(root, snap, ctx) {
  const name = ctx.session?.name;
  if (!name) return;
  ctxs.set(name, ctx);
  if (!isOpen()) { if (root.childNodes.length) root.replaceChildren(); boxes.delete(name); return; }
  let b = boxes.get(name);
  if (!b || b.root !== root) {
    b = { root, q: { type: "all", q: "", sort: "new" }, data: null, items: [], file: null };
    boxes.set(name, b);
    root.classList.add("flib-panel");
    paint(b, name);
    load(b, name);
  }
}

export default function registerPanel(h) {
  hub = h;
  hub.addSlot("session.aside", { id: "files", opener: false, title: () => hub.t("web.library.title"), render });
  hub.addSessionAction({ id: "files", label: () => hub.t("web.library.title"), checked: () => isOpen(),
    run(s) { setOpen(s.name, !isOpen()); } });
  addEventListener("keydown", (e) => {   // Esc closes an open panel when nothing else took it (the lightbox takes it first)
    if (e.key !== "Escape" || e.defaultPrevented || !isOpen() || document.querySelector(".lightbox:not([hidden])")) return;
    if (!document.activeElement?.closest?.(".flib-panel")) return;
    const name = [...boxes.keys()].pop();
    if (name) setOpen(name, false);
  });
}
