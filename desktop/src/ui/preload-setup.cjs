"use strict";
// The install screen's bridge (hubapp://setup only): the state of the install, a call to try it again, one to show its
// log. The main process checks who asks. A sandboxed preload is CommonJS.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("hubApp", {
  get: () => ipcRenderer.invoke("app:setup:get"),
  retry: () => ipcRenderer.invoke("app:setup:retry"),
  showLog: () => ipcRenderer.invoke("app:setup:log"),
  // the hub is installed, only its first downloads did not come: its window all the same
  openHub: () => ipcRenderer.invoke("app:setup:open"),
  // the page's height, so the window fits what it says (a failure adds its words and buttons)
  fit: (height) => ipcRenderer.invoke("app:setup:fit", Number(height)),
  // the words of the screen each time they change
  onState: (fn) => {
    if (typeof fn !== "function") return;
    ipcRenderer.on("app:setup:state", (event, view) => fn(view));
  },
});
