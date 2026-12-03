"use strict";
// The find bar: the text goes to the main process, which searches the window under the bar; the count comes back.
const $ = (id) => document.getElementById(id);
const q = $("q"), count = $("count");

q.addEventListener("input", () => hubApp.find(q.value, true, false));
q.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    hubApp.find(q.value, !e.shiftKey, true);
  } else if (e.key === "Escape") {
    e.preventDefault();
    hubApp.close();
  }
});
$("prev").addEventListener("click", () => hubApp.find(q.value, false, true));
$("next").addEventListener("click", () => hubApp.find(q.value, true, true));
$("done").addEventListener("click", () => hubApp.close());

hubApp.onResult(({ active, total }) => {
  if (!q.value) count.textContent = "";
  else if (!total) count.textContent = count.dataset.none;
  else count.textContent = `${active} ${count.dataset.of} ${total}`;
  count.classList.toggle("none", !!q.value && !total);
  $("prev").disabled = $("next").disabled = !total;   // nothing to step through
});
$("prev").disabled = $("next").disabled = true;
hubApp.onFocus(() => {
  q.focus();
  q.select();
});
q.focus();
