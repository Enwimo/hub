// Was the app started by the login (spec §4: then no window, no Dock — the menu bar icon only)? Electron's
// `wasOpenedAtLogin` reads the launch's Apple Event, and a login item of SMAppService (macOS 13 and later, what
// `setLoginItemSettings` makes there) may come without the mark it looks for — it can say false at every login. So it is
// taken when it says yes, and otherwise the app asks the time: "open at login" is on and the app started within
// WINDOW_MS of the moment this account signed in. That moment is the start of the processes a sign-in starts and the
// login screen does not — this account's Dock, Finder, SystemUIServer (not loginwindow: it comes up with the login screen,
// minutes before a person may sign in), the earliest of them: one of them restarted later in the day leaves the others;
// none found — the system's boot. The one wrong guess it allows: a person who quits the app and opens it again in the
// first two minutes after signing in gets the quiet start, and the menu bar icon or a click on the Dock opens the window.
// Pure functions; darwin.mjs asks `ps` and the clock.

export const WINDOW_MS = 120000;
const SIGNED_IN = new Set(["Dock", "Finder", "SystemUIServer"]);

const LINE = /^\s*(\d+)\s+(\w{3}\s+\w{3}\s+\d{1,2}\s+\d{1,2}:\d{2}:\d{2}\s+\d{4})\s+(.+)$/;

// when this account signed in (ms), from `ps -axo uid=,lstart=,comm=` (LC_ALL=C): the earliest start of its Dock,
// Finder or SystemUIServer; null when there is none
export function sessionStart(psText, uid) {
  let best = null;
  for (const line of String(psText || "").split("\n")) {
    const m = LINE.exec(line);
    if (!m || Number(m[1]) !== uid) continue;
    const name = m[3].trim().split("/").at(-1);
    if (!SIGNED_IN.has(name)) continue;
    const t = Date.parse(m[2].replace(/\s+/g, " "));
    if (Number.isFinite(t) && (best === null || t < best)) best = t;
  }
  return best;
}

// reported — Electron's wasOpenedAtLogin; openAtLogin — the login item is on; appStart, session — ms
export function fromLogin({ reported = false, openAtLogin = false, appStart, session, window = WINDOW_MS }) {
  if (reported) return true;
  if (!openAtLogin || !Number.isFinite(appStart) || !Number.isFinite(session)) return false;
  const after = appStart - session;
  return after >= -5000 && after <= window;   // a login item may be started a moment before the Dock is
}
