import assert from "node:assert/strict";
import { test } from "node:test";

import { ENTITLEMENTS, SIGNED_WITH, fuses } from "../build/fuses.mjs";

test("the release fuses close Node and the inspector and check the archive", () => {
  assert.deepEqual(fuses(), {
    RunAsNode: false,
    EnableNodeOptionsEnvironmentVariable: false,
    EnableNodeCliInspectArguments: false,
    EnableEmbeddedAsarIntegrityValidation: true,
    OnlyLoadAppFromAsar: true,
    EnableCookieEncryption: true,
    GrantFileProtocolExtraPrivileges: false,
  });
});

test("one build: the release (Developer ID) keeps its cookies' key in the Keychain; only the e2e build keeps the inspector", () => {
  assert.equal(fuses({ flavor: "open" }).EnableCookieEncryption, true);   // no flavor any more (06.12): the signature decides
  assert.equal(fuses({ mode: "e2e" }).EnableNodeCliInspectArguments, true);
  assert.equal(fuses({ sign: "adhoc" }).EnableNodeCliInspectArguments, false);
  // the e2e build differs from the release in that fuse alone
  const a = fuses();
  const b = fuses({ mode: "e2e" });
  assert.deepEqual(Object.keys(a).filter((k) => a[k] !== b[k]), ["EnableNodeCliInspectArguments"]);
});

test("only a Developer ID build keeps its cookies' key in the Keychain: an ad hoc one would ask after every rebuild", () => {
  assert.equal(fuses({ sign: "developer-id" }).EnableCookieEncryption, true);
  assert.equal(fuses({ sign: "adhoc" }).EnableCookieEncryption, false);
  assert.equal(fuses({ mode: "e2e", sign: "adhoc" }).EnableCookieEncryption, false);
  // and that fuse alone
  const a = fuses({ sign: "developer-id" });
  const b = fuses({ sign: "adhoc" });
  assert.deepEqual(Object.keys(a).filter((k) => a[k] !== b[k]), ["EnableCookieEncryption"]);
});

test("two entitlements, each with its reason", () => {
  assert.deepEqual(Object.keys(ENTITLEMENTS).sort(), ["com.apple.security.cs.allow-jit", "com.apple.security.device.audio-input"]);
  for (const why of Object.values(ENTITLEMENTS)) assert.ok(why.length > 10);
});

test("the app gets both, its Renderer and GPU helpers the JIT, nobody one off the list", () => {
  assert.deepEqual(SIGNED_WITH.app, Object.keys(ENTITLEMENTS));
  assert.deepEqual(Object.keys(SIGNED_WITH).sort(), ["Helper (GPU)", "Helper (Renderer)", "app"]);
  for (const names of Object.values(SIGNED_WITH)) for (const n of names) assert.ok(n in ENTITLEMENTS, n);
  assert.deepEqual(SIGNED_WITH["Helper (Renderer)"], ["com.apple.security.cs.allow-jit"]);
});
