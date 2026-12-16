// Every module of the app parses: the main process's files import Electron, so the other tests read most of them as text
// and never load them; a module that does not even parse (a name declared twice) stops the app at its start with
// Electron's "A JavaScript error occurred in the main process". `node --check` parses each one without running it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");

function modules(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((f) => {
    const p = path.join(dir, f.name);
    if (f.isDirectory()) return f.name === "node_modules" ? [] : modules(p);
    return /\.(mjs|cjs|js)$/.test(f.name) ? [p] : [];
  });
}

test("every module of the app's source and build parses", () => {
  const files = [...modules(path.join(ROOT, "src")), ...modules(path.join(ROOT, "build"))];
  assert.ok(files.some((f) => f.endsWith(path.join("src", "main.mjs"))), "src/main.mjs is among them");
  assert.ok(files.some((f) => f.endsWith(path.join("platform", "darwin.mjs"))), "the Mac's file is among them");
  const bad = files.flatMap((f) => {
    const r = spawnSync(process.execPath, ["--check", f], { encoding: "utf8" });
    return r.status === 0 ? [] : [`${path.relative(ROOT, f)}: ${(r.stderr || "").split("\n").find((l) => /Error/.test(l)) || r.status}`];
  });
  assert.deepEqual(bad, []);
});
