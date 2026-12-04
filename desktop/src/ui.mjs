// The app's own screens with a script — the settings, the find bar and the install — as data: their HTML, the files they are made
// of, the policy of their pages and the check of who may call the main process from them. No Electron here (appui.mjs
// carries the screens out). Unlike a hub's window these two have a preload: a few narrow functions through
// contextBridge, and the main process answers only the very contents it made, on the screen's own origin.
//
// The pages are served by protocol.handle("hubapp") of the app's own session: hubapp://settings/ and hubapp://find/.

export const HOSTS = Object.freeze(["settings", "find", "setup", "screenpick"]);

// scripts and styles only from the screen's own files, nothing inline, nothing to the network
export const CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'none'; " +
  "form-action 'none'; base-uri 'none'; frame-ancestors 'none'";
// the screen picker also shows the pictures of the screens it offers, which the main process hands it as data: addresses
export const CSP_PICK = CSP.replace("img-src 'self'", "img-src 'self' data:");
export const cspOf = (host) => (host === "screenpick" ? CSP_PICK : CSP);

// the files of a screen, by path: [kind, file under src/ui/]; the HTML (path "/") is built, not read
export const FILES = Object.freeze({
  settings: { "/settings.js": ["js", "settings.js"], "/settings.css": ["css", "settings.css"] },
  find: { "/find.js": ["js", "find.js"], "/find.css": ["css", "find.css"] },
  setup: { "/setup.js": ["js", "setup.js"], "/setup.css": ["css", "setup.css"], "/logo.svg": ["svg", "logo.svg"] },
  screenpick: { "/screenpick.js": ["js", "screenpick.js"], "/screenpick.css": ["css", "screenpick.css"] },
});
// the files of the screens that are the core's own (a checkout reads them there, beside desktop/; a built app carries a
// copy in src/ui/): the hub's sign is its page's tab icon
export const CORE_FILES = Object.freeze({ "logo.svg": "modules/web/static/favicon/tab.svg" });
export const TYPES = Object.freeze({ html: "text/html; charset=utf-8", js: "text/javascript; charset=utf-8", css: "text/css; charset=utf-8",
  svg: "image/svg+xml" });

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// the find bar's three icons, drawn (a font may lack the arrows): strokes in the text color, no style attribute
const icon = (d) => `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ICON = { up: icon("M3.5 10.5 8 6l4.5 4.5"), down: icon("M3.5 5.5 8 10l4.5-4.5"), close: icon("M4 4l8 8M12 4l-8 8") };

function head(title, lang, css) {
  return `<!doctype html><html lang="${esc(lang)}" dir="${lang === "ar" ? "rtl" : "ltr"}"><head><meta charset="utf-8">
<meta name="color-scheme" content="light dark"><title>${esc(title)}</title><link rel="stylesheet" href="${css}"></head>`;
}

// the settings of the app: the global shortcut, open at login, keep the hub ready
export function settingsPage(tr, lang = "en") {
  const sw = (id, label, hint, hidden = false) => `<div class="row"${hidden ? " hidden" : ""}><div class="txt"><label for="${id}">${esc(label)}</label><p>${esc(hint)}</p></div>
<input type="checkbox" role="switch" id="${id}"></div>`;
  return `${head(tr("app.settings.title"), lang, "settings.css")}<body>
<main>
<div class="row"><div class="txt"><label id="sc-label">${esc(tr("app.settings.shortcut"))}</label><p>${esc(tr("app.settings.shortcut_hint"))}</p>
<p id="sc-msg" class="bad" role="status" data-busy="${esc(tr("app.settings.busy"))}" data-invalid="${esc(tr("app.settings.invalid"))}"></p></div>
<div class="ctl"><button type="button" id="sc" aria-labelledby="sc-label sc" data-recording="${esc(tr("app.settings.recording"))}" data-off="${esc(tr("app.settings.shortcut_off"))}"></button>
<button type="button" id="sc-clear" class="quiet" aria-describedby="sc-label">${esc(tr("app.settings.clear"))}</button></div></div>
${sw("login", tr("app.settings.login"), tr("app.settings.login_hint"))}
${sw("warm", tr("app.settings.warm"), tr("app.settings.warm_hint"))}
${sw("reports", tr("app.settings.reports"), tr("app.settings.reports_hint"), true)}
<p id="note" class="note" data-dev="${esc(tr("app.settings.login_dev"))}"></p>
</main>
<footer id="ver"></footer>
<script src="settings.js"></script>
</body></html>`;
}

// the find bar over a hub's window (⌘F)
export function findPage(tr, lang = "en") {
  return `${head(tr("app.find.title"), lang, "find.css")}<body>
<div id="bar" role="search">
<input type="search" id="q" placeholder="${esc(tr("app.find.placeholder"))}" aria-label="${esc(tr("app.find.placeholder"))}" autocomplete="off" spellcheck="false">
<span id="count" role="status" data-none="${esc(tr("app.find.none"))}" data-of="${esc(tr("app.find.of"))}"></span>
<button type="button" id="prev" aria-label="${esc(tr("app.find.prev"))}" title="${esc(tr("app.find.prev"))}">${ICON.up}</button>
<button type="button" id="next" aria-label="${esc(tr("app.find.next"))}" title="${esc(tr("app.find.next"))}">${ICON.down}</button>
<button type="button" id="done" aria-label="${esc(tr("app.find.close"))}" title="${esc(tr("app.find.close"))}">${ICON.close}</button>
</div>
<script src="find.js"></script>
</body></html>`;
}

// the install of a hub (spec of the Mac app §6): its steps and bar, no question. The words come from the main process
// (install.render); the page only puts them in place. "Try again" and "Show the log" are there once it stopped, "Open
// the hub" too when the hub is installed and only its first downloads did not come
export function setupPage(tr, lang = "en") {
  return `${head(tr("app.setup.title_install"), lang, "setup.css")}<body>
<main aria-busy="true">
<header><img src="logo.svg" alt="" width="44" height="44"><div><h1 id="title"></h1><p id="sub"></p></div></header>
<ol id="steps" aria-label="${esc(tr("app.setup.steps"))}"></ol>
<div id="bar" role="progressbar" aria-label="${esc(tr("app.setup.progress"))}" aria-valuemin="0" aria-valuemax="100"><b></b></div>
<div class="foot"><span id="left"></span><span id="speed"></span></div>
<div id="error" role="alert" hidden><p id="words"></p>
<div class="acts"><button type="button" id="retry" class="primary">${esc(tr("app.setup.retry"))}</button>
<button type="button" id="open" hidden>${esc(tr("app.setup.open_hub"))}</button>
<button type="button" id="log">${esc(tr("app.setup.show_log"))}</button></div></div>
<p id="note" class="note"></p>
</main>
<script src="setup.js"></script>
</body></html>`;
}

// what to share when a page asks to record the screen (spec §3.1): the app's own window over the hub's. The pictures and
// the names of the screens and windows come from the main process; the page only draws them and sends back one id
export function screenPickPage(tr, lang = "en") {
  return `${head(tr("app.screen.title"), lang, "screenpick.css")}<body>
<main aria-busy="true">
<header><h1 id="title">${esc(tr("app.screen.title"))}</h1><p id="sub" data-text="${esc(tr("app.screen.sub"))}"></p></header>
<div id="tabs" role="group" aria-label="${esc(tr("app.screen.kinds"))}" hidden>
<button type="button" id="tab-screen" data-kind="screen" aria-pressed="false">${esc(tr("app.screen.tab_screens"))}</button>
<button type="button" id="tab-window" data-kind="window" aria-pressed="false">${esc(tr("app.screen.tab_windows"))}</button>
</div>
<div id="grid" role="radiogroup" aria-label="${esc(tr("app.screen.grid"))}" hidden></div>
<p id="loading" role="status">${esc(tr("app.screen.loading"))}</p>
<p id="none" role="status" hidden>${esc(tr("app.screen.none"))}</p>
<div id="denied" role="alert" hidden><h2>${esc(tr("app.screen.denied_title"))}</h2><p>${esc(tr("app.screen.denied"))}</p>
<button type="button" id="settings">${esc(tr("app.screen.open_settings"))}</button></div>
</main>
<footer><button type="button" id="cancel">${esc(tr("app.screen.cancel"))}</button>
<button type="button" id="share" class="primary" disabled>${esc(tr("app.screen.share"))}</button></footer>
<script src="screenpick.js"></script>
</body></html>`;
}

// who may call the main process from a screen: the one contents the app made for it (`mine`), the screen's top frame,
// on its own host. A frame of another page — however it got into that contents — is refused
export function senderOk(sender, host) {
  const { url, isMainFrame, mine } = sender || {};
  if (!mine || !isMainFrame || typeof url !== "string") return false;
  let u;
  try {
    u = new URL(url);
  } catch {
    return false;
  }
  return u.protocol === "hubapp:" && u.host === host && !u.username && !u.password;
}

// the answer of the protocol handler for hubapp://<host>/<path>: what to serve, or null (404)
export function route(url, pages) {
  let u;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  if (u.protocol !== "hubapp:" || !HOSTS.includes(u.host)) return null;
  if (u.pathname === "/" || u.pathname === "") return pages[u.host] ? { kind: "html", html: pages[u.host]() } : null;
  const file = FILES[u.host]?.[u.pathname];
  return file ? { kind: file[0], file: file[1] } : null;
}
