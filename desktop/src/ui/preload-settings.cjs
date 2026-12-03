"use strict";
// The settings screen's bridge (hubapp://settings only): three narrow functions, each one call of the main process,
// which checks who asks and what. Nothing else of Electron reaches the page. A sandboxed preload is CommonJS.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("hubApp", {
  get: () => ipcRenderer.invoke("app:settings:get"),
  // the page's height, so the window fits what it says
  fit: (height) => ipcRenderer.invoke("app:settings:fit", Number(height)),
  // the screen waits for a new key (true) or does not (false): the shortcut in force is let go meanwhile
  recording: (on) => ipcRenderer.invoke("app:settings:recording", on === true),
  setOption: (key, value) => ipcRenderer.invoke("app:settings:option", String(key), value === true),
  // a keydown {code, metaKey, ctrlKey, altKey, shiftKey}, or null: no global shortcut
  setShortcut: (e) => ipcRenderer.invoke("app:settings:shortcut", e && typeof e === "object" ? {
    code: String(e.code), metaKey: e.metaKey === true, ctrlKey: e.ctrlKey === true, altKey: e.altKey === true, shiftKey: e.shiftKey === true,
  } : null),
});
