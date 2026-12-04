// The menus of the app as data: the menu bar, the menu bar icon's menu and the Dock's. A spec is
// {label, role, type, accelerator, enabled, visible, checked, submenu, action: [name, ...args]} — Electron's menu
// template, but a press is an `action` that darwin.mjs carries out (no function inside: the specs are plain data, so a
// test reads them). Every text is an app.* key through tr(key, params).
//
// model: {appName, appVersion, hubs: [{name, title, waiting, state}], current: <name of the hub the menus act on> | null,
// appUpdate?}. state is the hub's own (main.mjs Hub.state): "ok", "busy", "old", "starting", "foreign", "down",
// "stuck", "missing"; installed: false — the window of a hub not installed yet (nothing to remove). appUpdate: the app's
// own update (update.mjs Updater.view: {state, version, how, why}), absent where the app has nowhere to ask.
import * as waiting from "./waiting.mjs";

const SEP = { type: "separator" };

// the app's own update in its menu: check, "Update Hub to X" (or "Download Hub X" where the app cannot replace itself),
// the download under way, or the .dmg after a failure; null — the app has nowhere to ask (a checkout)
export function updateItem(model, tr) {
  const u = model.appUpdate;
  if (!u) return null;
  if (u.state === "downloading" || u.state === "ready") return { label: tr("app.update.downloading", { version: u.version }), enabled: false };
  if (u.state === "error") return { label: tr("app.update.download", { version: u.version }), action: ["downloadAppUpdate"] };
  if (u.state === "available" && u.version) {
    return { label: tr(u.how === "squirrel" ? "app.update.install" : "app.update.download", { version: u.version }), action: ["installAppUpdate"] };
  }
  return { label: tr(u.state === "checking" ? "app.update.checking" : "app.update.check"), enabled: u.state !== "checking", action: ["checkAppUpdate"] };
}

export function currentOf(model) {
  return model.hubs.find((h) => h.name === model.current) || null;
}

// the hub is running (its service answers); "old" has no proof but is a live program of a hub older than the app
function live(hub) {
  return !!hub && (hub.state === "ok" || hub.state === "busy" || hub.state === "old");
}

// nobody answers on the hub's port: not running ("down"), not for long ("stuck"), or no service at all ("missing")
export function silent(hub) {
  return !!hub && (hub.state === "down" || hub.state === "stuck" || hub.state === "missing");
}

// "Turn on" only where the hub does not answer at all: a running hub has nothing to turn on, and "turn off" on a
// service that is already off would only fail
export function serviceVerb(hub) {
  return silent(hub) ? "on" : "off";
}

function hubLabel(h) {
  return h.waiting > 0 ? `${h.title} (${waiting.trayTitle(h.waiting)})` : h.title;
}

function appMenu(model, tr) {
  return {
    label: model.appName,
    submenu: [
      { label: tr("app.menu.about", { name: model.appName }), action: ["about"] },
      ...[updateItem(model, tr)].filter(Boolean),
      SEP,
      { label: tr("app.menu.hub_settings"), accelerator: "Command+,", enabled: !!currentOf(model), action: ["hubSettings"] },
      { label: tr("app.menu.app_settings"), action: ["appSettings"] },
      SEP,
      { label: tr("app.menu.services"), role: "services" },
      SEP,
      { label: tr("app.menu.hide", { name: model.appName }), role: "hide" },
      { label: tr("app.menu.hide_others"), role: "hideOthers" },
      { label: tr("app.menu.show_all"), role: "unhide" },
      SEP,
      // its own item, not the role: the sheet "the hub keeps running" belongs to this press only (darwin.mjs askQuit)
      { label: tr("app.menu.quit", { name: model.appName }), accelerator: "Command+Q", action: ["quit"] },
    ],
  };
}

function editMenu(model, tr) {
  return {
    label: tr("app.menu.edit"),
    role: "editMenu",
    submenu: [
      { label: tr("app.menu.undo"), role: "undo" },
      { label: tr("app.menu.redo"), role: "redo" },
      SEP,
      { label: tr("app.menu.cut"), role: "cut" },
      { label: tr("app.menu.copy"), role: "copy" },
      { label: tr("app.menu.paste"), role: "paste" },
      { label: tr("app.menu.paste_match"), role: "pasteAndMatchStyle" },
      { label: tr("app.menu.select_all"), role: "selectAll" },
      SEP,
      { label: tr("app.menu.find"), accelerator: "CommandOrControl+F", action: ["find"] },
      { label: tr("app.menu.find_next"), accelerator: "CommandOrControl+G", action: ["findNext"] },
      { label: tr("app.menu.find_prev"), accelerator: "Shift+CommandOrControl+G", action: ["findPrev"] },
      SEP,
      { label: tr("app.menu.speech"), submenu: [
        { label: tr("app.menu.start_speaking"), role: "startSpeaking" },
        { label: tr("app.menu.stop_speaking"), role: "stopSpeaking" },
      ] },
    ],
  };
}

function viewMenu(model, tr) {
  return {
    label: tr("app.menu.view"),
    role: "viewMenu",
    submenu: [
      { label: tr("app.menu.reload"), role: "reload" },
      SEP,
      { label: tr("app.menu.zoom_in"), role: "zoomIn" },
      { label: tr("app.menu.zoom_out"), role: "zoomOut" },
      { label: tr("app.menu.zoom_reset"), role: "resetZoom" },
      SEP,
      { label: tr("app.menu.fullscreen"), role: "togglefullscreen" },
      // the developer tools are not in the menu: only the keys, ⌥⌘I, as in a browser (spec §4)
      { label: tr("app.menu.devtools"), role: "toggleDevTools", accelerator: "Alt+Command+I", visible: false },
    ],
  };
}

function hubMenu(model, tr) {
  const hub = currentOf(model);
  const items = [];
  if (model.hubs.length > 1 && hub) items.push({ label: hub.title, enabled: false }, SEP);
  const verb = serviceVerb(hub);
  items.push(
    { label: tr("app.menu.open_browser"), enabled: !!hub && hub.state === "ok", action: ["openBrowser"] },
    { label: tr("app.menu.update_hub"), enabled: !!hub, action: ["updateHub"] },
    SEP,
    { label: tr("app.menu.restart_hub"), enabled: live(hub), action: ["restartHub"] },
    verb === "on"
      ? { label: tr("app.menu.on_hub"), enabled: !!hub, action: ["onHub"] }
      : { label: tr("app.menu.off_hub"), enabled: live(hub), action: ["offHub"] },
    SEP,
    { label: tr("app.menu.show_log"), enabled: !!hub, action: ["showLog"] },
    { label: tr("app.menu.show_folder"), enabled: !!hub, action: ["showFolder"] },
    SEP,
    // a hub that is on this machine: not the window of one still to be installed (model.installed)
    { label: tr("app.menu.remove_hub"), enabled: !!hub && hub.installed !== false, action: ["removeHub"] },
  );
  // named by what it holds (the hub's service: its browser page, update, restart, log, folder, removal), not "Hub": the
  // app's own menu is called that in every language
  return { label: tr("app.menu.server"), submenu: items };
}

function windowMenu(model, tr) {
  const items = [
    { label: tr("app.menu.close"), role: "close" },   // ⌘W: hides a hub's window (the page stays), closes the settings
    { label: tr("app.menu.minimize"), role: "minimize" },
    { label: tr("app.menu.zoom"), role: "zoom" },
  ];
  if (model.hubs.length) {
    items.push(SEP);
    for (const h of model.hubs) items.push({ label: hubLabel(h), type: "checkbox", checked: h.name === model.current, action: ["reveal", h.name] });
  }
  items.push(SEP, { label: tr("app.menu.front"), role: "front" });
  return { label: tr("app.menu.window"), role: "window", submenu: items };
}

function helpMenu(model, tr) {
  return {
    label: tr("app.menu.help"),
    role: "help",
    submenu: [
      { label: tr("app.menu.docs"), action: ["docs"] },
      { label: tr("app.menu.report"), action: ["report"] },
    ],
  };
}

export function menuBar(model, tr) {
  return [appMenu(model, tr), editMenu(model, tr), viewMenu(model, tr), hubMenu(model, tr), windowMenu(model, tr), helpMenu(model, tr)];
}

// what the menu bar icon says in words: its tooltip and the first line of its menu
export function trayState(model, tr) {
  const n = waiting.total(model.hubs);
  if (n > 0) return tr("app.tray.waiting", { n });
  if (model.hubs.length && model.hubs.every(silent)) return tr("app.tray.down");
  return tr("app.tray.ok");
}

export function trayMenu(model, tr) {
  const n = waiting.total(model.hubs);
  const items = [
    { label: trayState(model, tr), enabled: false },
    SEP,
    { label: tr("app.tray.open"), action: ["open"] },
  ];
  if (n > 0) items.push({ label: tr("app.tray.show_waiting", { n }), action: ["revealWaiting"] });
  if (model.hubs.length) {
    items.push(SEP);
    for (const h of model.hubs) items.push({ label: hubLabel(h), action: ["reveal", h.name] });
  }
  // a release waiting for the press: in the menu bar icon's menu too, where an app without a window is reached
  const up = model.appUpdate?.state === "available" && model.appUpdate.version ? updateItem(model, tr) : null;
  items.push(SEP, ...(up ? [up] : []), { label: tr("app.menu.app_settings"), action: ["appSettings"] }, SEP,
    { label: tr("app.menu.quit", { name: model.appName }), action: ["quit"] });
  return items;
}

export function dockMenu(model, tr) {
  return model.hubs.map((h) => ({ label: hubLabel(h), action: ["reveal", h.name] }));
}
