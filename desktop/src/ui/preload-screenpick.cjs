"use strict";
// The screen picker's bridge (hubapp://screenpick only): five narrow calls, each one call of the main process, which
// checks who asks and that the id is one it offered. Nothing else of Electron reaches the page.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("hubApp", {
  get: () => ipcRenderer.invoke("app:screen:get"),
  choose: (id) => ipcRenderer.invoke("app:screen:choose", String(id)),
  cancel: () => ipcRenderer.invoke("app:screen:cancel"),
  // the page's height, so the sheet fits what it says
  fit: (height) => ipcRenderer.invoke("app:screen:fit", Number(height)),
  openSettings: () => ipcRenderer.invoke("app:screen:settings"),
});
