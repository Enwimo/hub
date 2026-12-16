// The app's texts: the app.* keys of the core's catalogs (i18n/<lang>.json). A built app carries a copy of them next
// to its code; a checkout reads them from the core beside desktop/. No key in a language — the English text; none in
// English either — the key itself, as the core does (core/i18n.py).
import fs from "node:fs";
import path from "node:path";

const cache = new Map();

function folders(appRoot) {
  return [path.join(appRoot, "i18n"), path.join(appRoot, "..", "i18n")];
}

// the app.* texts of a language, or null when the app has no catalog of it at all
function catalog(appRoot, lang) {
  const id = `${appRoot}|${lang}`;
  if (cache.has(id)) return cache.get(id);
  let out = null;
  if (/^[a-z]{2}(-[A-Z]{2})?$/.test(lang)) {
    for (const dir of folders(appRoot)) {
      try {
        const all = JSON.parse(fs.readFileSync(path.join(dir, `${lang}.json`), "utf8"));
        out = Object.fromEntries(Object.entries(all).filter(([k]) => k.startsWith("app.")));
        break;
      } catch { /* the next place */ }
    }
  }
  cache.set(id, out);
  return out;
}

// the catalog's language for a wish like "ru-RU", "pt-BR", "zh-Hans-CN": the exact one, then its first part
export function pick(appRoot, wishes) {
  for (const w of wishes || []) {
    if (typeof w !== "string") continue;
    const parts = w.split(/[-_]/);
    const tries = [w, `${parts[0]}-${(parts.at(-1) || "").toUpperCase()}`, parts[0].toLowerCase()];
    if (parts[0].toLowerCase() === "zh") tries.unshift("zh-CN");
    for (const t of tries) if (catalog(appRoot, t)) return t;
  }
  return "en";
}

export function t(appRoot, lang, key, params = {}) {
  const text = catalog(appRoot, lang)?.[key] ?? catalog(appRoot, "en")?.[key] ?? key;
  return String(text).replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
}
