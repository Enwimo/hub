// The context menu of a hub's window (Electron has none by default): as data, from the facts of Chromium's
// "context-menu" event. Anything that goes to the browser goes through policy.externalOk — an item that is not allowed
// is not in the menu — and darwin.mjs checks it again when the item is pressed.
import * as policy from "./policy.mjs";

const LINK_SCHEMES = new Set(["http:", "https:", "mailto:"]);

// params: the event's params (linkURL, srcURL, mediaType, isEditable, selectionText, editFlags, misspelledWord,
// dictionarySuggestions, x, y); entry — the hub the window belongs to
export function items(params, entry, tr) {
  const out = [];
  const p = params || {};
  const word = typeof p.misspelledWord === "string" ? p.misspelledWord : "";
  if (p.isEditable && word) {
    const suggestions = Array.isArray(p.dictionarySuggestions) ? p.dictionarySuggestions.filter((s) => typeof s === "string" && s).slice(0, 5) : [];
    for (const s of suggestions) out.push({ label: s, action: ["replace", s] });
    out.push({ label: tr("app.ctx.add_word"), action: ["addWord", word] }, { type: "separator" });
  }
  const link = typeof p.linkURL === "string" ? p.linkURL : "";
  const linkParsed = link ? policy.parse(link) : null;
  if (linkParsed && LINK_SCHEMES.has(linkParsed.protocol)) {
    if (policy.externalOk(link)) out.push({ label: tr("app.ctx.open_link"), action: ["openLink", link] });
    out.push({ label: tr("app.ctx.copy_link"), action: ["copyLink", link] }, { type: "separator" });
  }
  if (p.mediaType === "image") {
    out.push({ label: tr("app.ctx.copy_image"), action: ["copyImage", Number(p.x) || 0, Number(p.y) || 0] });
    if (typeof p.srcURL === "string" && policy.downloadOk(p.srcURL, entry)) out.push({ label: tr("app.ctx.save_image"), action: ["saveImage", p.srcURL] });
    out.push({ type: "separator" });
  }
  const f = p.editFlags || {};
  if (p.isEditable) {
    out.push(
      { label: tr("app.menu.cut"), role: "cut", enabled: f.canCut !== false },
      { label: tr("app.menu.copy"), role: "copy", enabled: f.canCopy !== false },
      { label: tr("app.menu.paste"), role: "paste", enabled: f.canPaste !== false },
      { label: tr("app.menu.select_all"), role: "selectAll", enabled: f.canSelectAll !== false },
    );
  } else if (typeof p.selectionText === "string" && p.selectionText.trim()) {
    out.push({ label: tr("app.menu.copy"), role: "copy" }, { label: tr("app.menu.select_all"), role: "selectAll" });
  }
  while (out.length && out[out.length - 1].type === "separator") out.pop();
  return out;
}
