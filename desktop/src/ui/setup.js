"use strict";
// The install screen: puts in place the words the main process sends (install.render) — the steps with their marks,
// the bar, the time left, the failure with "Try again" and "Show the log". It asks nothing.
const $ = (id) => document.getElementById(id);

function step(s) {
  const li = document.createElement("li");
  li.className = s.state;
  li.dataset.step = s.id;
  const mark = document.createElement("span");
  mark.className = "mark";
  mark.setAttribute("aria-hidden", "true");
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = s.label;
  const detail = document.createElement("span");
  detail.className = "detail";
  detail.textContent = s.detail;
  li.append(mark, name, detail);
  if (s.state === "now") li.setAttribute("aria-current", "step");
  return li;
}

function show(v) {
  if (!v) return;
  document.body.dataset.status = v.status;
  $("title").textContent = v.title;
  document.title = v.title;
  $("sub").textContent = v.sub;
  $("sub").hidden = !v.sub;
  $("steps").replaceChildren(...v.steps.map(step));
  const pct = Math.round(v.share * 100);
  $("bar").firstElementChild.style.width = `${pct}%`;
  $("bar").setAttribute("aria-valuenow", String(pct));
  $("left").textContent = v.left;
  $("speed").textContent = v.speed;
  const failed = v.status === "failed";
  $("error").hidden = !v.action;   // stopped: "Try again"; no hub and nothing running: "Install the hub"
  $("words").textContent = v.error;
  $("words").hidden = !v.error;
  $("retry").textContent = v.action;
  $("open").hidden = !v.open;   // the hub is installed, only its first downloads did not come: it opens all the same
  $("open").textContent = v.open || "";
  $("log").hidden = !v.log;
  $("note").textContent = v.note;
  $("note").hidden = failed;
  document.querySelector("main").setAttribute("aria-busy", String(v.status === "running"));
  if (v.action && document.activeElement === document.body) $("retry").focus();
}

$("retry").addEventListener("click", () => hubApp.retry());
$("open").addEventListener("click", () => hubApp.openHub());
$("log").addEventListener("click", () => hubApp.showLog());
hubApp.onState(show);
hubApp.get().then(show);
// the window as tall as what it says, both ways: the document's own height never goes under the window's
const main = document.querySelector("main");
new ResizeObserver(() => hubApp.fit(Math.ceil(main.getBoundingClientRect().height))).observe(main);
