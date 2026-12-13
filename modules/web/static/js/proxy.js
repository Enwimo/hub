// Settings → Accounts. Only the editor's inputs hold a draft. No URL in a snapshot, signature or data attribute.
import { el } from "./dom.js";
import { t } from "./i18n.js";
import { group, row, rowButton } from "./setrows.js";

function editor(policy, id, label, mode, names, send, close) {
  const form = el("form", "proxy-form");
  const pick = el("select", "eng-pick");
  pick.setAttribute("aria-label", label);
  for (const key of [id ? "inherit" : "auto", "direct", "custom"]) {
    const option = el("option", null, names[key]);
    option.value = key;
    option.selected = key === mode;
    pick.append(option);
  }
  const input = (title) => {
    const field = el("input");
    field.type = "password";
    field.autocomplete = "new-password";
    field.dir = "ltr";
    field.maxLength = 2048;
    field.placeholder = title;
    field.setAttribute("aria-label", title);
    return field;
  };
  const url = input(t("web.proxy.address")), bypass = input(t("web.proxy.bypass"));
  const fields = el("div", "eng-code proxy-fields");
  const note = el("p", "sp-h");
  note.setAttribute("role", "status");
  const actions = el("div", "sp-r");
  const save = el("button", "btn small primary", t("web.secrets.save"));
  const clear = () => { url.value = bypass.value = ""; };
  const cancel = rowButton(t("web.engines.cancel"), () => { clear(); close(); });
  const choose = () => {
    clear();
    note.textContent = "";
    fields.replaceChildren();
    if (pick.value === "custom") {
      fields.append(url, bypass, el("p", "sp-h", t("web.proxy.replace")));
      url.required = true;
    }
  };
  pick.value = mode;
  pick.addEventListener("change", choose);
  choose();
  actions.append(cancel, save);
  form.append(pick, fields, actions, note);
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (save.disabled) return;
    const body = { do: "proxy", rev: policy.rev, ...(id ? { engine: id } : {}), mode: pick.value };
    if (pick.value === "custom") Object.assign(body, { url: url.value, no_proxy: bypass.value });
    clear();
    pick.disabled = url.disabled = bypass.disabled = save.disabled = cancel.disabled = true;
    const result = await send(body);
    if (!result.error || result.status === 409) { close(); return; }
    note.textContent = result.error;
    pick.disabled = url.disabled = bypass.disabled = save.disabled = cancel.disabled = false;
  });
  return form;
}

export function proxySection(policy, engines, send) {
  if (!policy) return null;   // previous page server
  const title = t("web.proxy.title");
  if (policy.broken) return group(title, [el("p", "sp-h", t("web.proxy.broken"))]);
  const names = { auto: t("web.proxy.auto"), inherit: t("web.proxy.inherit"),
    direct: t("web.proxy.direct"), custom: t("web.proxy.custom") };
  const hints = { claude: t("web.proxy.claude"), both: t("web.proxy.both"), environment: t("web.proxy.environment"),
    hub: t("web.proxy.from_hub", { route: names[policy.hub.mode] }) };
  const box = el("div", "eng-proxy");
  function draw(editing = null) {
    function entry(id, label, choice, hint) {
      const open = editing === id;
      const actions = policy.values && !open
        ? [rowButton(t("web.secrets.edit"), () => draw(id))] : [];
      const line = row({ label, hint, value: names[choice.mode], actions });
      return open ? [line, editor(policy, id, label, choice.mode, names, send, () => draw())] : [line];
    }
    const rows = entry("", t("web.proxy.hub"), policy.hub, policy.hub.mode === "auto"
      ? policy.telegram ? t("web.proxy.telegram") : hints.environment : "");
    for (const e of engines) {
      const choice = policy.engines[e.id];
      if (choice) rows.push(...entry(e.id, e.label, choice, hints[choice.source]));
    }
    rows.push(el("p", "sp-h proxy-info", t("web.proxy.apply")));
    if (!policy.values) rows.push(el("p", "sp-h", t("web.secrets.no_values_remote")));
    box.replaceChildren(group(title, rows));
  }
  draw();
  return box;
}
