// The context menu of a hub's window on screen: contextmenu.mjs decides what is in it, this pops it up and carries a press
// out. Every address that leaves for the browser is checked again here by policy.externalOk.
import { BrowserWindow, Menu, clipboard, shell } from "electron";

import * as contextmenu from "./contextmenu.mjs";
import * as policy from "./policy.mjs";

// contents — the hub's web contents; hub — its Hub (entry); tr(key, params)
export function show(contents, hub, params, { tr, log = () => {} }) {
  const specs = contextmenu.items(params, hub.entry, tr);
  if (!specs.length) return;
  const act = {
    replace: (word) => contents.replaceMisspelling(word),
    addWord: (word) => contents.session.addWordToSpellCheckerDictionary(word),
    openLink: (url) => (policy.externalOk(url) ? shell.openExternal(url) : log(`not opened: ${String(url).slice(0, 200)}`)),
    copyLink: (url) => clipboard.writeText(String(url)),
    copyImage: (x, y) => contents.copyImageAt(x, y),
    saveImage: (url) => (policy.downloadOk(url, hub.entry) ? contents.downloadURL(url) : log(`image not saved: ${String(url).slice(0, 200)}`)),
  };
  const menu = Menu.buildFromTemplate(specs.map(({ action, ...rest }) => {
    if (!action) return rest;
    const [name, ...args] = action;
    return { ...rest, click: () => Object.hasOwn(act, name) && act[name](...args) };
  }));
  menu.popup({ window: BrowserWindow.fromWebContents(contents) || undefined });
}
