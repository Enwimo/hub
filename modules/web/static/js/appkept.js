// The phone app's keeper of the hub's stream (spec d3626933 §2.2): in a window marked "AgentsHubData/1" the page's
// stream asks kept=1, and the app's proxy answers it from the phone — first what it kept of its last connection to the
// hub, then the live frames:
//   kept            {"gen": N} — a generation follows (0: none kept)
//   kept-snapshot   the snapshot of that connection, as the hub sent it
//   kept-patch      each patch after it, as the hub sent it
//   kept-end        {"live": true|false} — true: what was kept is the connection still open, the page is live at once;
//                   false: it is the hub as last seen — shown with "connecting" until the next live `snapshot`
// then the ordinary `snapshot` and `patch` of the connection. The kept frames go through the same applyPatch as the live
// ones; one it cannot apply (a frame lost on the phone) — the page asks kept=fresh: the app drops what it kept and
// starts a new connection. Elsewhere nothing changes: the stream is the hub's, kept=1 is never sent.
import { on as appData } from "./appdata.js";
import { applyPatch } from "./stream-delta.js";

export const keeping = appData;

// the page's stream: the hub's, or the keeper's (fresh — what it kept could not be used)
export const streamUrl = (fresh = false) => "/api/stream?delta=2" + (keeping ? `&kept=${fresh ? "fresh" : "1"}` : "");

const parse = (text) => { try { return JSON.parse(text); } catch { return null; } };

// The kept frames of one stream, applied apart from the page's state until kept-end: then on.kept(snap, live, gen) —
// snap null when nothing was kept — or on.fresh() when a kept frame did not apply. A stream that got `kept` is the
// keeper's (me.__keeper): the app moves its connection itself when the way to the hub changes
export function followKept(me, on) {
  let snap = null, gen = 0, broken = false;
  me.addEventListener("kept", (e) => { me.__keeper = true; snap = null; broken = false; gen = parse(e.data)?.gen || 0; });
  me.addEventListener("kept-snapshot", (e) => { snap = parse(e.data); broken = !snap; });
  me.addEventListener("kept-patch", (e) => {
    if (broken || !snap) { broken = true; return; }
    const p = parse(e.data);
    const next = p && applyPatch(snap, p);
    if (next) snap = next;
    else broken = true;
  });
  me.addEventListener("kept-end", (e) => {
    if (broken) return on.fresh();
    on.kept(snap, !!parse(e.data)?.live && !!snap, gen);
  });
}
