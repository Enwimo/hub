// The value field of a secret card (core/secretcard.py, modules/web/secretcardweb.py): a session asked for a key with
// `hub secret ask`, the owner types the value here and it goes into the hub's vault — POST /api/secrets/card, one request
// straight to the page's process. The value lives only in this field's node: no draft, no answer queue, no localStorage;
// the card's answer the core records names the secret, never the value. Only on a way that carries values (GET
// /api/secrets `values`: this computer, the tailnet, the Hub app) is there a field; elsewhere the card says where to type
// it, and its button «Won't give it» works as on any card. A new name takes the sites and the switch as the owner leaves
// them here; a replace changes only the value (the rights and fields of a secret are its owner's, on the Secrets tab),
// with the tab's PIN when one is set — for this save alone. Pasted text is checked as copied: JSON is squeezed into one
// line, a text of several lines or longer than the vault keeps is refused before the field could cut it.
import { el } from "./dom.js";
import { post } from "./api.js";
import { t } from "./i18n.js";

const MIN = 4, MAX = 4096;     // modules/secrets/vault.VALUE_MIN, VALUE_MAX
const focused = new Set();     // cards whose field took the cursor once: a later redraw does not take it from the owner
let gate = null;               // GET /api/secrets once per page load: {values, via, pin, cards_done}

// -> the state, or null when the request failed (not kept: the next card asks again)
function info(again = false) {
  if (!gate || again) {
    const p = fetch("/api/secrets", { headers: { "X-Hub": "1" } }).then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((g) => {
        if (!g && gate === p) gate = null;
        return g;
      });
    gate = p;
  }
  return gate;
}

// the card drawn again on the state now (a PIN set meanwhile, the name there meanwhile), with what was typed kept; a
// failed request keeps the card as it is and says why the save did not go
async function redraw(box, f, asker, req, block, why, err) {
  const g = await info(true);
  if (!g) { err.textContent = why; return; }
  const kept = [".sc-value", ".sc-login"].map((s) => box.querySelector(s)?.value || "");
  box.replaceChildren();
  draw(box, f, asker, req, block, g);
  [".sc-value", ".sc-login"].forEach((s, i) => {
    const x = box.querySelector(s);
    if (x && kept[i]) { x.value = kept[i]; x.dispatchEvent(new Event("input", { bubbles: true })); }
  });
}

function field(type, label, cls) {
  const i = el("input", cls);
  i.type = type;
  i.autocomplete = "off";
  i.spellcheck = false;
  i.setAttribute("autocapitalize", "off");
  i.setAttribute("aria-label", label);
  return i;
}

function row(label, ...nodes) {
  const r = el("div", "sc-row");
  r.append(el("span", "sc-label", label), ...nodes);
  return r;
}

// what a paste becomes: {text} to put in, {note} to say under the field, or {refused} — nothing goes in
export function pasted(raw) {
  const text = String(raw ?? "");
  if (/[\r\n]/.test(text.trim())) {
    try {
      const one = JSON.stringify(JSON.parse(text));
      if (one.length >= MIN && one.length <= MAX) return { text: one, note: t("web.secretcard.json") };
    } catch { /* not JSON: several lines the vault cannot keep */ }
    return { refused: t("web.secretcard.too_big", { min: MIN, max: MAX }) };
  }
  const one = text.replace(/[\r\n]+$/, "");
  if (one.length > MAX) return { refused: t("web.secretcard.too_big", { min: MIN, max: MAX }) };
  return { text: one };
}

function sitesBox(block) {
  const box = el("div", "sc-sites");
  const add = (origin, on) => {
    const lab = el("label", "sc-site"), c = el("input");
    c.type = "checkbox";
    c.checked = on;
    c.value = origin;
    lab.append(c, document.createTextNode(origin));
    box.insertBefore(lab, more);
  };
  const more = field("text", t("web.secretcard.add_site"), "sc-more");
  more.placeholder = t("web.secretcard.add_site");
  more.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !more.value.trim()) return;
    e.preventDefault();
    const v = more.value.trim();
    add(v.includes("://") ? v : `https://${v}`, true);
    more.value = "";
  });
  box.append(more);
  (block.sites || []).forEach((s) => add(s, true));
  box.chosen = () => [...box.querySelectorAll("input[type=checkbox]:checked")].map((c) => c.value);
  return box;
}

export function secretField(f, asker, req, block) {
  const box = el("div", "secret-field");
  box.dataset.item = block.item;
  info().then((g) => draw(box, f, asker, req, block, g || {}));
  return box;
}

function draw(box, f, asker, req, block, g) {
  if (!g.values) {   // Cloudflare or another way where the encryption ends outside the hub: no field at all
    box.append(el("p", "sc-remote", t(g.via === "cloudflare" ? "web.secrets.no_values_cloudflare" : "web.secrets.no_values_remote")));
    return;
  }
  const err = el("p", "error-text"), note = el("p", "sc-note");
  err.setAttribute("role", "alert");
  const value = field("password", t("web.secretcard.value"), "sc-value");
  value.autocomplete = "new-password";   // as the tab's value fields: browsers ignore "off" on a password field
  const eye = el("button", "btn small quiet sc-eye", t("web.secretcard.show"));   // to check what was pasted
  eye.type = "button";
  eye.addEventListener("click", () => {
    value.type = value.type === "password" ? "text" : "password";
    eye.textContent = t(value.type === "password" ? "web.secretcard.show" : "web.secretcard.hide");
  });
  const login = block.login && !block.exists ? field("text", t("web.secretcard.login"), "sc-login") : null;
  const replace = !!block.exists;
  const sites = replace ? null : sitesBox(block);
  const cmd = el("input");
  cmd.type = "checkbox";
  cmd.checked = !!block.commands;
  const pin = replace && g.pin && g.pin !== "unset" ? field("password", t("web.secretcard.pin"), "sc-pin") : null;
  if (pin) Object.assign(pin, { inputMode: "numeric", autocomplete: "one-time-code", maxLength: 12 });   // as the tab's PIN
  const save = el("button", "btn primary sc-save", t(replace ? "web.secretcard.replace" : "web.secretcard.save"));
  save.type = "button";
  const check = () => {
    const v = value.value;
    note.textContent = v !== v.trim() ? t("web.secretcard.spaces") : note.dataset.json ? t("web.secretcard.json") : "";
    save.disabled = v.length < MIN || v.length > MAX || (pin && !pin.value);
  };
  value.addEventListener("paste", (e) => {
    const got = pasted(e.clipboardData?.getData("text"));
    e.preventDefault();
    err.textContent = got.refused || "";
    if (got.refused) return;
    value.value = got.text;
    note.dataset.json = got.note ? "1" : "";
    check();
  });
  value.addEventListener("input", () => { delete note.dataset.json; err.textContent = ""; check(); });
  pin?.addEventListener("input", check);
  // Enter saves, as a form's field would (the card is no <form> of its own: no browser's "save the password?")
  for (const x of [value, pin, login].filter(Boolean)) {
    x.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      e.preventDefault();
      if (!save.disabled) save.click();
    });
  }
  const rows = [];
  if (replace) {
    const now = t("web.secretcard.now", { sites: (block.now_sites || []).join(", ") || "—",
      commands: t(block.now_commands ? "web.secretcard.yes" : "web.secretcard.no"),
      fields: (block.now_fields || []).join(", ") || "—" });
    rows.push(el("p", "sc-now", now));
    if ((block.more_sites || []).length) rows.push(el("p", "sc-now", t("web.secretcard.more_sites", { sites: block.more_sites.join(", ") })));
  }
  if (login) rows.push(row(t("web.secretcard.login"), login));
  const valueRow = el("div", "sc-value-row");
  valueRow.append(value, eye);
  rows.push(row(t("web.secretcard.value"), valueRow), note);
  if (sites) {
    rows.push(row(t("web.secretcard.sites"), sites));
    const lab = el("label", "sc-cmd");
    lab.append(cmd, document.createTextNode(t("web.secretcard.commands")));
    rows.push(lab);
  }
  if (pin) rows.push(row(t("web.secretcard.pin"), pin, el("span", "sc-hint", t("web.secretcard.pin_hint"))));
  const btns = el("div", "btns sc-btns");
  btns.append(save);
  rows.push(err, btns);
  box.append(...rows);
  check();
  let rev = block.rev || "";
  save.addEventListener("click", async () => {
    save.disabled = true;
    err.textContent = "";
    const body = { session: asker, request_id: req.request_id, value: value.value };
    if (login && login.value) body.login = login.value;
    if (replace) Object.assign(body, { rev, ...(pin ? { pin: pin.value } : {}) });
    else Object.assign(body, { sites: sites.chosen(), commands: cmd.checked });
    const res = await post("/api/secrets/card", body);
    if (pin) pin.value = "";
    if (!res.error) return done(f, box, value);
    if (res.data?.rev) rev = res.data.rev;   // replaced or added meanwhile: the owner decides again on the version now
    if (res.data?.code === "exists" && !replace) {
      return redraw(box, f, asker, req, { ...block, exists: true, rev, now_sites: [], now_fields: [] }, res.error, err);
    }
    if (res.data?.code === "pin" && !pin) {   // a PIN set after this page loaded: the card asks for it now
      return redraw(box, f, asker, req, { ...block, rev }, res.error, err);
    }
    err.textContent = res.error;
    check();
  });
  // the server fell between the vault and the fact (or the page lost the answer): the card finishes itself, no value
  if ((g.cards_done || []).includes(req.request_id)) {
    post("/api/secrets/card", { session: asker, request_id: req.request_id }).then((res) => { if (!res.error) done(f, box, value); });
  }
  // the cursor goes into the value once, unless the owner is typing a message (a paste there would go to the chat)
  const msg = document.getElementById("msg");
  if (!focused.has(req.request_id) && !(msg && msg.value) && f.isConnected) {
    focused.add(req.request_id);
    value.focus({ preventScroll: true });
  } else if (!focused.has(req.request_id)) {
    requestAnimationFrame(() => {
      if (!focused.has(req.request_id) && f.isConnected && !(msg && msg.value)) { focused.add(req.request_id); value.focus({ preventScroll: true }); }
    });
  }
}

// the card folds as an answered one: a sent card shows only its line (.sent-line, dock.css), here the saved one
function done(f, box, value) {
  value.value = "";
  box.replaceChildren();
  const line = el("p", "sent-line sc-done", t("web.secretcard.saved"));
  line.setAttribute("role", "status");
  f.append(line);
  f.classList.add("sent");
  gate = null;   // the next card asks again: cards_done and the vault changed
}
