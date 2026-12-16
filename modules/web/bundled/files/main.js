// "Files" — the library of every agent's files: what agents sent you, wrote, named in their answers, and what you
// attached (core/library.py gathers them from the feeds, modules/web/library.py answers /api/library). A preinstalled
// plugin: a view of the ☰ menu (#/x/files), on the place of the feed; the groups by agent on the left (on a phone — a
// choice above the tiles), the tabs by type with their counts, the page's search field, tiles or a list.
import * as lib from "./lib.js";

let hub = null;
const el = (...a) => hub.el(...a);
const q = { group: "all", type: "all", q: "", sort: "new" };
let view = localStorage.getItem("hub.files.view") === "list" ? "list" : "grid";
let data = null, items = [], loading = false, root = null, parts = null, typed = null, more = null;

function query(page) {
  return { ...q, snap: page ? data?.snap : null, page: page || 0 };
}

async function fetchPage(page = 0) {
  if (loading) return;
  loading = true;
  const got = await lib.load(query(page));
  loading = false;
  if (got.error || got.off) { data = { ...(data || {}), error: got.error, off: got.off }; return paint(); }
  if (!page || got.expired) items = [];
  data = got;
  items = items.concat(got.items || []);
  paint();
}

function reload() { items = []; data = data && { ...data, items: [] }; fetchPage(0); }

// while the view is open: the history is still being gathered — the first page again soon (it grows); afterwards only
// a look at what came since (the pill), without touching the tiles already shown
const GATHER_MS = 3000, PEEK_MS = 30000;
let timer = null;
const gathering = () => { const p = data?.progress; return !!p && (!p.live || p.done < p.total); };
function tick() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    if (!root?.isConnected) return;
    if (gathering()) await fetchPage(0);
    else if (data?.snap && !loading) {
      const got = await lib.load({ ...query(0), snap: data.snap });
      if (!got.error && !got.off && got.snap === data.snap && got.changed !== data.changed) { data.changed = got.changed; paint(); }
    }
    tick();
  }, gathering() ? GATHER_MS : PEEK_MS);
}

function setQ(k, v) {
  if (q[k] === v) return;
  q[k] = v;
  if (k !== "type") q.type = "all";
  reload();
}

// the left column: every file, the recent, what was sent to you, each agent (its executors under it), the removed, folders
function groupRow(id, label, n, icon) {
  const b = el("button", "flib-group");
  b.type = "button";
  b.setAttribute("aria-current", String(q.group === id));
  if (icon) b.append(hub.icon(icon));
  b.append(el("span", "flib-gname", label));
  if (n != null) b.append(el("span", "flib-n", String(n)));
  b.addEventListener("click", () => setQ("group", id));
  return b;
}

function groupList(g) {
  const out = [groupRow("all", hub.t("web.library.all"), g?.all, "file"), groupRow("recent", hub.t("web.library.recent"), null, "clock"),
    groupRow("sent", hub.t("web.library.sent"), g?.sent, "send")];
  if (g?.agents?.length) {
    out.push(el("h4", "flib-h", hub.t("web.library.agents")));
    for (const a of g.agents) {
      out.push(groupRow("agent:" + a.name, a.name, a.n));
      if (a.executors && (q.group === "agent:" + a.name || q.group === "executors:" + a.name)) {
        const sub = groupRow("executors:" + a.name, hub.t("web.library.executors"), a.executors);
        sub.classList.add("flib-sub");
        out.push(sub);
      }
    }
  }
  if (g?.removed) out.push(groupRow("removed", hub.t("web.library.removed"), g.removed, "close"));
  out.push(el("h4", "flib-h", hub.t("web.library.folders")));
  const folders = el("a", "flib-group");
  folders.href = lib.filesHome();
  folders.target = "_blank";
  folders.rel = "noopener";
  folders.append(hub.icon("dir"), el("span", "flib-gname", hub.t("web.library.project_folders")));
  out.push(folders);
  return out;
}

// a phone: the groups are a choice above the tiles
function groupSelect(g) {
  const s = el("select", "flib-select flib-groups");
  s.setAttribute("aria-label", hub.t("web.library.group"));
  const add = (id, label) => { const o = el("option", null, label); o.value = id; o.selected = q.group === id; s.append(o); };
  add("all", hub.t("web.library.all"));
  add("recent", hub.t("web.library.recent"));
  add("sent", hub.t("web.library.sent"));
  for (const a of g?.agents || []) add("agent:" + a.name, hub.t("web.library.agent_n", { name: a.name, count: a.n }));
  if (g?.removed) add("removed", hub.t("web.library.removed"));
  s.addEventListener("change", () => setQ("group", s.value));
  return s;
}

function headTools() {
  const box = el("div", "flib-tools");
  const sort = el("select", "flib-select");
  sort.setAttribute("aria-label", hub.t("web.library.sort"));
  const names = { new: hub.t("web.library.sort_new"), old: hub.t("web.library.sort_old"), name: hub.t("web.library.sort_name") };
  for (const k of ["new", "old", "name"]) {
    const o = el("option", null, names[k]);
    o.value = k;
    o.selected = q.sort === k;
    sort.append(o);
  }
  sort.addEventListener("change", () => setQ("sort", sort.value));
  const toggle = (v, icon, label) => {
    const b = el("button", "flib-ib");
    b.type = "button";
    b.setAttribute("aria-pressed", String(view === v));
    b.setAttribute("aria-label", label);
    b.title = label;
    b.append(hub.icon(icon));
    b.addEventListener("click", () => { view = v; localStorage.setItem("hub.files.view", v); paint(); });
    return b;
  };
  box.append(sort, toggle("grid", "board", hub.t("web.library.view_grid")), toggle("list", "menu", hub.t("web.library.view_list")));
  return box;
}

function status() {
  if (data?.error) {
    const p = el("div", "flib-empty");
    const again = el("button", "btn quiet", hub.t("web.library.retry"));
    again.type = "button";
    again.addEventListener("click", reload);
    p.append(el("p", null, hub.t("web.library.failed")), again);
    return p;
  }
  if (data?.off) return el("div", "flib-empty", hub.t("web.library.off"));
  if (!items.length && !loading && data && !gathering()) {
    const e = el("div", "flib-empty");
    e.append(el("h3", null, q.q || q.group !== "all" ? hub.t("web.library.none_found") : hub.t("web.library.empty")),
      el("p", null, hub.t("web.library.empty_hint")));
    return e;
  }
  return null;
}

function notes() {
  const out = [];
  const p = data?.progress;
  if (p && (!p.live || p.done < p.total)) {
    out.push(el("div", "flib-note", hub.t("web.library.gathering", { done: p.done, total: p.total })));
  }
  if (data?.changed) {
    const b = el("button", "flib-pill", hub.t("web.library.new_files", { count: data.changed }));
    b.type = "button";
    b.addEventListener("click", reload);
    out.push(b);
  }
  return out;
}

function paint() {
  if (!root) return;
  if (!parts) {
    parts = { side: el("nav", "flib-side"), main: el("section", "flib-main"), head: el("div", "flib-top"),
      tabs: el("div"), notes: el("div", "flib-notes"), body: el("div", "flib-body"), sentinel: el("div", "flib-more") };
    parts.side.setAttribute("aria-label", hub.t("web.library.groups"));
    parts.main.append(parts.head, parts.tabs, parts.notes, parts.body, parts.sentinel);
    root.replaceChildren(parts.side, parts.main);
    root.classList.add("flib");
    more = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting) && data?.more && !loading) fetchPage((data.page || 0) + 1);
    }, { rootMargin: "600px" });
    more.observe(parts.sentinel);
  }
  const g = data?.groups;
  parts.side.replaceChildren(...groupList(g));
  const title = el("h2", "flib-title", hub.t("web.library.title"));
  parts.head.replaceChildren(title, groupSelect(g), typed?.node || "", headTools());
  parts.tabs.replaceChildren(lib.tabs(hub, data?.counts, q.type, (k) => setQ("type", k)));
  parts.notes.replaceChildren(...notes());
  const grid = el("div", view === "list" ? "flib-list" : "flib-grid");
  const list = () => items;
  grid.append(...items.map((it) => lib.tile(hub, it, { list, row: view === "list" })));
  const st = status();
  parts.body.replaceChildren(st || grid);
}

export default function register(h) {
  hub = h;   // its styles come with the manifest ("css"): on the page before the first draw
  hub.addView({
    id: "files", title: hub.t("web.library.title"), subtitle: hub.t("web.library.hint"), icon: "dir",
    search: { placeholder: hub.t("web.library.search"), query(text) { setQ("q", text.trim()); } },
    render(r) {
      if (root !== r) {
        root = r;
        parts = null;
        if (hub.capabilities?.viewSearch && hub.searchField) {   // a phone: the page's search field is not beside the view
          typed = hub.searchField({ placeholder: hub.t("web.library.search"), text: q.q, mic: false,
            onInput(text) { setQ("q", text.trim()); } });
          typed.node.classList.add("flib-search");
        }
        paint();
        if (!data) { reload(); tick(); }   // opened by its address: the first draw comes without show()
      }
    },
    show() { reload(); tick(); },
    hide() { clearTimeout(timer); },
  });
}
