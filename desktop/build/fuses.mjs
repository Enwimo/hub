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
  EnableCookieEncryption: true,                  // the team's build; the open one (ad hoc) turns it off below
  GrantFileProtocolExtraPrivileges: false,       // file: is not used
};

// flavor: "team" (Developer ID) or "open" (ad hoc: the Keychain would ask again after every update); mode: "release"
// or "e2e"
export function fuses({ flavor = "team", mode = "release" } = {}) {
  const out = { ...FUSES };
  if (flavor === "open") out.EnableCookieEncryption = false;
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
