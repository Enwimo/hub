// The fuses of the built app: flipped by the build before signing (@electron/fuses),
// read back by the release check — a fuse that differs stops the release. Data only here, so the table is tested.
//
// "release" is what people get; "e2e" is the same code built for Playwright, which needs the inspector of the main
// process (EnableNodeCliInspectArguments) — that build is never published.

export const FUSES = {
  RunAsNode: false,                              // ELECTRON_RUN_AS_NODE would make the signed binary any Node
  EnableNodeOptionsEnvironmentVariable: false,   // NODE_OPTIONS, NODE_EXTRA_CA_CERTS: not needed
  EnableNodeCliInspectArguments: false,          // --inspect to the main process
  EnableEmbeddedAsarIntegrityValidation: true,   // a changed app.asar does not start
  OnlyLoadAppFromAsar: true,                     // the code only from the checked app.asar
  EnableCookieEncryption: true,                  // a Developer ID build only: an ad hoc one turns it off below
  GrantFileProtocolExtraPrivileges: false,       // file: is not used
};

// flavor: "team" or "open"; mode: "release" or "e2e"; sign: "developer-id" or "adhoc" (the open build always, a team
// build without its certificate, a check build). The key of the cookies lives in the login Keychain, and its item lets
// in the program that made it: by its Developer ID that is every later build, by an ad hoc signature only that one
// build — every rebuild would ask the person for the Keychain's password, from each of its processes
export function fuses({ flavor = "team", mode = "release", sign = "developer-id" } = {}) {
  const out = { ...FUSES };
  if (flavor === "open" || sign !== "developer-id") out.EnableCookieEncryption = false;
  if (mode === "e2e") out.EnableNodeCliInspectArguments = true;
  return out;
}

// the entitlements of the hardened runtime, every one with its reason: anything else stops the release
export const ENTITLEMENTS = {
  "com.apple.security.cs.allow-jit": "V8's JIT (the app and its Renderer and GPU helpers)",
  "com.apple.security.device.audio-input": "the microphone of the page's voice input",
};

// who is signed with which of them (tools/package/desktop.py signs, its check reads them back): the app all, the
// Renderer and GPU helpers the JIT, every other program of the bundle none
export const SIGNED_WITH = {
  app: Object.keys(ENTITLEMENTS),
  "Helper (Renderer)": ["com.apple.security.cs.allow-jit"],
  "Helper (GPU)": ["com.apple.security.cs.allow-jit"],
};
