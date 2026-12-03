import assert from "node:assert/strict";
import { test } from "node:test";

import { ENTITLEMENTS, fuses } from "../build/fuses.mjs";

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

test("the open build has no cookie encryption; only the e2e build keeps the inspector", () => {
  assert.equal(fuses({ flavor: "open" }).EnableCookieEncryption, false);
  assert.equal(fuses({ mode: "e2e" }).EnableNodeCliInspectArguments, true);
  assert.equal(fuses({ flavor: "open" }).EnableNodeCliInspectArguments, false);
  // the e2e build differs from the release in that fuse alone
  const a = fuses();
  const b = fuses({ mode: "e2e" });
  assert.deepEqual(Object.keys(a).filter((k) => a[k] !== b[k]), ["EnableNodeCliInspectArguments"]);
});

test("two entitlements, each with its reason", () => {
  assert.deepEqual(Object.keys(ENTITLEMENTS).sort(), ["com.apple.security.cs.allow-jit", "com.apple.security.device.audio-input"]);
  for (const why of Object.values(ENTITLEMENTS)) assert.ok(why.length > 10);
});
