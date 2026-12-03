"use strict";
// The app's settings screen: draws what the main process says and sends back narrow changes through window.hubApp
// (preload-settings.cjs). The main process checks every value again.
const $ = (id) => document.getElementById(id);
const sc = $("sc"), msg = $("sc-msg");
let state = null;
let recording = false;

function show(s, problem) {
  state = s;
  sc.textContent = recording ? sc.dataset.recording : (s.display || sc.dataset.off);
  sc.classList.toggle("rec", recording);
  $("sc-clear").hidden = !s.shortcut || recording;
  $("login").checked = s.openAtLogin;
  $("warm").checked = s.keepWarm;
  $("reports").checked = s.crashReports;
  $("reports").closest(".row").hidden = !s.reports;   // a build that reports nothing has nothing to switch
  $("ver").textContent = s.version;
  $("note").textContent = s.loginReal ? "" : $("note").dataset.dev;
  const bad = problem || (s.shortcutStatus === "busy" ? "busy" : "");
  msg.textContent = bad ? msg.dataset[bad] || "" : "";
}

function stop() {
  if (!recording) return;
  recording = false;
  hubApp.recording(false);   // the shortcut in force comes back
  if (state) show(state);
}

sc.addEventListener("click", () => {
  if (recording || !state) return;   // (the first state has not come yet)
  recording = true;
  hubApp.recording(true);    // the shortcut in force is let go: pressing it would never reach this page
  show(state);
});
sc.addEventListener("blur", stop);
$("sc-clear").addEventListener("click", async () => show(await hubApp.setShortcut(null)));

document.addEventListener("keydown", async (e) => {
  if (!recording) return;
  if (e.code === "Escape") {
    e.preventDefault();
    stop();
    return;
  }
  if (/^(Control|Alt|Shift|Meta)(Left|Right)$/.test(e.code)) return;   // a modifier alone: wait for its key
  e.preventDefault();
  const r = await hubApp.setShortcut({ code: e.code, metaKey: e.metaKey, ctrlKey: e.ctrlKey, altKey: e.altKey, shiftKey: e.shiftKey });
  recording = false;
  show(r.state, r.result === "ok" ? "" : r.result);
}, true);

for (const [id, key] of [["login", "openAtLogin"], ["warm", "keepWarm"], ["reports", "crashReports"]]) {
  $(id).addEventListener("change", async (e) => show(await hubApp.setOption(key, e.target.checked)));
}

hubApp.get().then((s) => show(s));
// the window is as tall as the page: a message that comes (the key is taken) makes room for itself
new ResizeObserver(() => hubApp.fit(document.documentElement.scrollHeight)).observe(document.body);
