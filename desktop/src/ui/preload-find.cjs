"use strict";
// The find bar's bridge (hubapp://find only): look for text in the window under it, close, and hear the count back.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("hubApp", {
  find: (text, forward, next) => ipcRenderer.invoke("app:find:query", String(text), forward !== false, next === true),
  close: () => ipcRenderer.invoke("app:find:close"),
  onResult: (cb) => ipcRenderer.on("app:find:result", (_e, r) => cb({ active: Number(r?.active) || 0, total: Number(r?.total) || 0 })),
  onFocus: (cb) => ipcRenderer.on("app:find:focus", () => cb()),
});
