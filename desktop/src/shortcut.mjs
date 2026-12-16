// The global shortcut (⌥⇧Space by default): what the app accepts, how it is written for Electron and for a person.
// An accelerator here is "<modifiers>+<key>" in Electron's words, modifiers in the order Control, Alt, Shift, Command.
// Pure functions: the settings screen sends the raw key event, the main process validates it here and nowhere else.

export const DEFAULT = "Alt+Shift+Space";

const MOD_ALIASES = new Map([
  ["control", "Control"], ["ctrl", "Control"],
  ["alt", "Alt"], ["option", "Alt"],
  ["shift", "Shift"],
  ["command", "Command"], ["cmd", "Command"],
]);
const MOD_ORDER = ["Control", "Alt", "Shift", "Command"];
const NAMED = ["Space", "Tab", "Return", "Up", "Down", "Left", "Right", "Home", "End", "PageUp", "PageDown"];
const PUNCT = ["-", "=", "[", "]", ";", "'", ",", ".", "/", "\\", "`"];
const KEYS = new Set([
  ...Array.from({ length: 26 }, (_, i) => String.fromCharCode(65 + i)),
  ...Array.from({ length: 10 }, (_, i) => String(i)),
  ...Array.from({ length: 24 }, (_, i) => `F${i + 1}`),
  ...NAMED, ...PUNCT,
]);
const CODE_KEYS = new Map([
  ["Space", "Space"], ["Tab", "Tab"], ["Enter", "Return"], ["ArrowUp", "Up"], ["ArrowDown", "Down"],
  ["ArrowLeft", "Left"], ["ArrowRight", "Right"], ["Home", "Home"], ["End", "End"], ["PageUp", "PageUp"],
  ["PageDown", "PageDown"], ["Minus", "-"], ["Equal", "="], ["BracketLeft", "["], ["BracketRight", "]"],
  ["Semicolon", ";"], ["Quote", "'"], ["Comma", ","], ["Period", "."], ["Slash", "/"], ["Backslash", "\\"],
  ["Backquote", "`"],
]);

function keyName(k) {
  if (typeof k !== "string") return null;
  const named = NAMED.find((n) => n.toLowerCase() === k.toLowerCase());
  const key = named || (k.length === 1 || /^[Ff]\d{1,2}$/.test(k) ? k.toUpperCase() : null);
  return key && KEYS.has(key) ? key : null;
}

// "Alt+Shift+Space" (any case, Option/Cmd/Ctrl for the long names) → the canonical text, or null: it must have a key
// the app knows, no repeated modifier and Control or Alt — a global shortcut with only ⌘ or ⇧ would take keys every
// other app uses (⌘C, ⇧A)
export function normalize(accel) {
  if (typeof accel !== "string" || accel.length > 40) return null;
  const parts = accel.split("+");
  const key = keyName(parts.pop());
  if (!key) return null;
  const mods = new Set();
  for (const p of parts) {
    const m = MOD_ALIASES.get(p.trim().toLowerCase());
    if (!m || mods.has(m)) return null;
    mods.add(m);
  }
  if (!mods.has("Control") && !mods.has("Alt")) return null;
  return [...MOD_ORDER.filter((m) => mods.has(m)), key].join("+");
}

// a keydown of the settings screen ({code, metaKey, ctrlKey, altKey, shiftKey}) → the accelerator, or null
export function fromKeyEvent(e) {
  if (!e || typeof e !== "object" || typeof e.code !== "string") return null;
  const code = e.code;
  let key = CODE_KEYS.get(code);
  let m;
  if (!key && (m = /^Key([A-Z])$/.exec(code))) key = m[1];
  else if (!key && (m = /^Digit(\d)$/.exec(code))) key = m[1];
  else if (!key && (m = /^F(\d{1,2})$/.exec(code))) key = `F${Number(m[1])}`;
  if (!key) return null;
  const mods = [e.ctrlKey === true && "Control", e.altKey === true && "Alt", e.shiftKey === true && "Shift", e.metaKey === true && "Command"].filter(Boolean);
  return normalize([...mods, key].join("+"));
}

const SYMBOLS = { Control: "⌃", Alt: "⌥", Shift: "⇧", Command: "⌘" };
const KEY_SYMBOLS = { Return: "↩", Up: "↑", Down: "↓", Left: "←", Right: "→", Tab: "⇥" };

// for a person, as macOS writes it: ⌃⌥⇧⌘ then the key
export function display(accel) {
  const n = normalize(accel);
  if (!n) return "";
  const parts = n.split("+");
  const key = parts.pop();
  return parts.map((m) => SYMBOLS[m]).join("") + (KEY_SYMBOLS[key] || key);
}
