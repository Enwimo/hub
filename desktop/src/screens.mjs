// The app's own screen in a hub's window when the hub cannot show its page: built here as
// plain HTML with no script at all; its buttons are links to hubapp://action/<verb>, which the main process carries
// out (policy.action). Served by protocol.handle("hubapp") with a policy that allows nothing but its inline style.

export const CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'";

const STATES = {
  starting: { title: "app.status.starting", hint: "app.status.starting_hint", actions: [] },
  busy: { title: "app.status.busy", hint: "app.status.retrying", actions: [] },
  down: { title: "app.status.down", hint: "app.status.down_hint", actions: ["retry"] },
  // no hello: an older hub — or any program on the port, nothing proves which. No "open in the browser" here: the
  // browser would hand that program the hub's cookie (bound to 127.0.0.1, not to the port)
  old: { title: "app.status.old", hint: "app.status.old_hint", actions: ["retry"] },
  foreign: { title: "app.status.foreign", hint: "app.status.foreign_hint", actions: ["retry"] },
  // the main hub's folder is there, its service is not (spec §6.1): the line's install again, which keeps the data
  missing: { title: "app.status.missing", hint: "app.status.missing_hint", actions: ["repair"] },
  // its service is there and the hub has not answered for STUCK_MS: its log, and `hub on` (a service taken off comes back)
  stuck: { title: "app.status.stuck", hint: "app.status.stuck_hint", actions: ["start", "log"] },
};
const BUTTONS = { retry: "app.status.retry", repair: "app.status.repair", start: "app.status.start", log: "app.status.log" };

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function known(state) {
  return Object.hasOwn(STATES, state);
}

// state — one of STATES; tr(key) — the text in the window's language; dark — the system look
export function status(state, tr, { lang = "en", dark = false } = {}) {
  const s = known(state) ? STATES[state] : STATES.down;   // (own keys only: "constructor" is not a state)
  const rtl = lang === "ar";
  const buttons = s.actions
    .map((a, i) => `<a class="b${i ? "" : " p"}" href="hubapp://action/${a}">${esc(tr(BUTTONS[a]))}</a>`)
    .join("");
  const bg = dark ? "#1c1c1e" : "#f5f5f7";
  const fg = dark ? "#f5f5f7" : "#1d1d1f";
  const muted = dark ? "#a1a1a6" : "#6e6e73";
  const line = dark ? "#3a3a3c" : "#d2d2d7";
  return `<!doctype html><html lang="${esc(lang)}" dir="${rtl ? "rtl" : "ltr"}"><head><meta charset="utf-8">
<title>${esc(tr(s.title))}</title><style>
html,body{height:100%;margin:0}body{display:flex;align-items:center;justify-content:center;background:${bg};color:${fg};
font:14px/1.5 -apple-system,"SF Pro Text","Segoe UI",system-ui,sans-serif}
main{max-width:440px;padding:32px;text-align:center}h1{font-size:20px;margin:0 0 8px}p{color:${muted};margin:0 0 24px}
.b{display:inline-block;margin:0 6px;padding:7px 16px;border-radius:7px;border:1px solid ${line};color:${fg};text-decoration:none}
.p{background:#0a66ff;border-color:#0a66ff;color:#fff}.b:focus-visible{outline:3px solid #0a66ff80;outline-offset:2px}
</style></head><body><main data-state="${esc(state)}"><h1>${esc(tr(s.title))}</h1><p>${esc(tr(s.hint))}</p>${buttons}</main></body></html>`;
}
