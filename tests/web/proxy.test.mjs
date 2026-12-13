// Settings on an old server, and the actual form on a synthetic engine registry. No browser or network.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.events = {}; this.value = ""; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(k, v) { this[k] = v; }
  addEventListener(event, handle) { this.events[event] = handle; }
  focus() {}
  all(tag) { return [...(this.tag === tag ? [this] : []), ...this.children.flatMap(n => n.all(tag))]; }
}
globalThis.addEventListener = () => {};
globalThis.document = { createElement: tag => new Element(tag), getElementById: () => null };
const messages = JSON.parse(readFileSync(new URL("../../i18n/en.json", import.meta.url), "utf8"));
globalThis.fetch = async () => ({ ok: true, json: async () => ({ lang: "en", messages, fallback: {} }) });
const { proxySection } = await import("../../modules/web/static/js/proxy.js");
const rows = [{ id: "third", label: "Third engine" }];
const policy = { rev: "old", values: true, hub: { mode: "auto" }, engines: { third: { mode: "inherit", source: "claude" } } };

test("no setting on an older server, read only on a connection that cannot carry secrets", () => {
  assert.equal(proxySection(undefined, rows), null);
  const block = proxySection({ ...policy, values: false }, rows);
  assert.equal(block.all("button").length, 0);
  assert.match(JSON.stringify(block), /Claude Code/);
});

test("a replacement is write-only, switching to direct discards the draft, a new engine has a row", async () => {
  const sent = [];
  const block = proxySection(policy, rows, async data => { sent.push(data); return {}; });
  assert.match(JSON.stringify(block), /Third engine/);
  block.all("button")[1].events.click();
  const [pick] = block.all("select");
  pick.value = "custom";
  pick.events.change();
  const [url] = block.all("input");
  assert.equal(url.type, "password");
  assert.equal(url.value, "");
  url.value = "http://example.invalid";
  pick.value = "direct";
  pick.events.change();
  assert.equal(url.value, "");
  await block.all("form")[0].events.submit({ preventDefault() {} });
  assert.deepEqual(sent, [{ do: "proxy", rev: "old", engine: "third", mode: "direct" }]);
  assert.doesNotMatch(JSON.stringify(block), /example.invalid/);
});

test("editing a custom hub route never pre-fills a secret, and clears both fields even on failure", async () => {
  const sent = [];
  const block = proxySection({ ...policy, hub: { mode: "custom" } }, rows, async data => {
    sent.push(data);
    return { error: "Save failed" };
  });
  block.all("button")[0].events.click();
  const [url, bypass] = block.all("input");
  assert.equal(url.value + bypass.value, "");
  url.value = "http://example.invalid";
  bypass.value = "skip.invalid";
  await block.all("form")[0].events.submit({ preventDefault() {} });
  assert.deepEqual(sent, [{ do: "proxy", rev: "old", mode: "custom", url: "http://example.invalid", no_proxy: "skip.invalid" }]);
  assert.doesNotMatch(JSON.stringify(block), /\.invalid/);
  assert.match(JSON.stringify(block), /Save failed/);
});
