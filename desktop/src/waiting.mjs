// "Waiting for you" as the app shows it: the number on the Dock icon and beside the menu bar icon. The count is the
// page's own (sidebar.js openQuestions): its window title is "(N) <hub name>" while N questions wait, the bare name
// otherwise. The app reads that title (page-title-updated) and adds nothing of its own to it. Pure functions.

const MAX = 999999;

// the questions waiting for the owner, from a page's title: "(3) Maps" → 3, "Maps" → 0
export function fromTitle(title) {
  const m = /^\((\d{1,6})\)(?:\s|$)/.exec(String(title ?? ""));
  return m ? Math.min(Number(m[1]), MAX) : 0;
}

export function total(hubs) {
  return hubs.reduce((n, h) => n + (h.waiting || 0), 0);
}

// the text beside the menu bar icon: nothing at 0, the number, "99+" past two digits
export function trayTitle(n) {
  if (!(n > 0)) return "";
  return n > 99 ? "99+" : String(n);
}

// the Dock badge's text: the same rule
export function badgeText(n) {
  return trayTitle(n);
}

// Dock only with a window: with a window shown or minimized (a minimized one lives in the Dock) the app is "regular";
// with none it is "accessory" — out of the Dock and the app switcher, the menu bar icon is its door
export function activationFor(windows) {
  return windows.some((w) => w.visible || w.minimized) ? "regular" : "accessory";
}

// the key of the global shortcut and of the Dock's "main hub": show the window, or hide it when it is the one in front
export function toggleAction({ exists, visible, focused, minimized }) {
  if (!exists || !visible || minimized) return "show";
  return focused ? "hide" : "show";
}
