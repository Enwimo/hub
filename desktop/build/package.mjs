// The Node half of the app's build (tools/package/desktop.py runs it; nothing here signs or sends):
//
//   node build/package.mjs package <job.json>   Hub.app from a staged copy of desktop/ and Electron's zip, fuses flipped
//   node build/package.mjs fuses <Hub.app>      the fuses of a built app, as JSON on stdout (the release check)
//
// job.json: {dir, out, arch: "arm64"|"x64", version, build, bundleId, flavor: "team"|"open", mode: "release"|"e2e",
// sign: "adhoc"|"developer-id" (how desktop.py will sign it: the fuses differ), zipDir, icon (an .icns or null), microphone (the English reason)}. The app is assembled by @electron/packager (the
// official packager, Electron Forge's own) without signing: desktop.py signs it after the fuses, from the inside out.
// The answer on stdout: {"app": <path of Hub.app>, "fuses": {...}}.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { packager } from "@electron/packager";
import { FuseV1Options, FuseVersion, flipFuses, getCurrentFuseWire } from "@electron/fuses";
import { ENTITLEMENTS, SIGNED_WITH, fuses } from "./fuses.mjs";

export const NAME = "Hub";
export const SCHEME = "icons8-hub";
export const MIN_MACOS = "13.5";
// what the app never carries: its tests, its build, the stand-in hubs of e2e, the docs
export const IGNORE = [/^\/test(\/|$)/, /^\/e2e(\/|$)/, /^\/build(\/|$)/, /^\/README\.md$/, /^\/\.[^/]*$/];

// the app's program: Hub.app/Contents/MacOS/Hub, or <folder>/Hub of a Linux build (only for the e2e of a packaged app)
function binary(app) {
  return app.endsWith(".app") ? path.join(app, "Contents", "MacOS", NAME) : path.join(app, NAME);
}

// the fuses of an app as {name: true|false|"default"}: the wire's state by its option's name
export async function read(app) {
  const wire = await getCurrentFuseWire(binary(app));
  const out = {};
  for (const [name, index] of Object.entries(FuseV1Options)) {
    if (typeof index !== "number") continue;
    const state = wire[index];
    // the wire's bytes: "1" on, "0" off, "r" removed by Electron
    out[name] = state === undefined ? "absent" : state === 0x31 ? true : state === 0x30 ? false
      : state === 0x72 ? "removed" : `byte ${state}`;
  }
  return out;
}

export async function flip(app, flavor, mode, sign) {
  const want = fuses({ flavor, mode, sign });
  const config = { version: FuseVersion.V1, resetAdHocDarwinSignature: false };
  for (const [name, on] of Object.entries(want)) {
    if (!(name in FuseV1Options)) throw new Error(`fuse ${name}: not in this @electron/fuses`);
    config[FuseV1Options[name]] = on;
  }
  await flipFuses(binary(app), config);
  return read(app);
}

// after the devDependencies are pruned: the folders they leave empty and npm's own lock of node_modules go too, so the
// asar holds only what the app runs
function tidy(dir) {
  const nm = path.join(dir, "node_modules");
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) if (e.isDirectory()) walk(path.join(d, e.name));
    if (d !== nm && fs.readdirSync(d).length === 0) fs.rmdirSync(d);
  };
  if (!fs.existsSync(nm)) return;
  fs.rmSync(path.join(nm, ".package-lock.json"), { force: true });
  walk(nm);
  if (fs.readdirSync(nm).length === 0) fs.rmdirSync(nm);
}

// Electron's license (MIT) and the notices of Chromium and what it carries (libffmpeg among them) must go with every
// copy: @electron/packager leaves them beside Hub.app, where the .dmg and the update's zip never take them. Into
// Contents/Resources, named as electron-builder names them there (tools/package/desktop.py LICENSES checks them)
export const LICENSES = Object.freeze({ LICENSE: "LICENSE.electron.txt", "LICENSES.chromium.html": "LICENSES.chromium.html" });
export function carryLicenses(made, app) {
  for (const [from, to] of Object.entries(LICENSES)) {
    const src = path.join(made, from);
    if (!fs.existsSync(src)) throw new Error(`packager left no ${from} beside the app: Electron's license must go inside`);
    fs.copyFileSync(src, path.join(app, "Contents", "Resources", to));
  }
}

export async function build(job) {
  for (const k of ["dir", "out", "arch", "version", "build", "bundleId", "flavor", "mode", "sign", "zipDir", "microphone"]) {
    if (job[k] === undefined || job[k] === null || job[k] === "") throw new Error(`job: no ${k}`);
  }
  if (!["arm64", "x64"].includes(job.arch)) throw new Error(`job: arch ${job.arch}`);
  if (!["adhoc", "developer-id"].includes(job.sign)) throw new Error(`job: sign ${job.sign}`);   // it decides a fuse
  const electron = JSON.parse(fs.readFileSync(path.join(job.dir, "node_modules", "electron", "package.json"), "utf8"));
  const [made] = await packager({
    dir: job.dir,
    out: job.out,
    name: NAME,
    executableName: NAME,
    platform: job.platform || "darwin",
    extraResource: job.extra || [],       // install/install.sh of this release: Contents/Resources/install/
    arch: job.arch,
    electronVersion: electron.version,
    electronZipDir: job.zipDir,          // the zip desktop.py fetched and checked; packager downloads nothing
    appVersion: job.version,
    buildVersion: job.build,
    appBundleId: job.bundleId,
    helperBundleId: `${job.bundleId}.helper`,
    appCategoryType: "public.app-category.developer-tools",
    darwinDarkModeSupport: true,
    icon: job.icon || undefined,
    asar: true,                           // with ElectronAsarIntegrity in Info.plist: the fuse checks it
    prune: true,                          // devDependencies (Electron, the packager, Playwright) stay out
    afterPrune: [async ({ buildPath }) => tidy(buildPath)],
    derefSymlinks: false,
    junk: true,
    ignore: IGNORE,
    overwrite: true,
    quiet: true,
    protocols: [{ name: NAME, schemes: [SCHEME] }],
    usageDescription: { Microphone: job.microphone },
    extendInfo: { LSMinimumSystemVersion: MIN_MACOS, NSHumanReadableCopyright: "Icons8" },
  });
  const app = (job.platform || "darwin") === "darwin" ? path.join(made, `${NAME}.app`) : made;
  if (!fs.existsSync(binary(app))) throw new Error(`packager made no ${binary(app)}`);
  if (app !== made) carryLicenses(made, app);
  const got = await flip(app, job.flavor, job.mode, job.sign);
  return { app, fuses: got, electron: electron.version };
}

async function main([cmd, arg]) {
  if (cmd === "package") {
    const job = JSON.parse(fs.readFileSync(arg, "utf8"));
    process.stdout.write(JSON.stringify(await build(job)) + "\n");
  } else if (cmd === "fuses") {
    process.stdout.write(JSON.stringify(await read(arg)) + "\n");
  } else if (cmd === "plan") {
    // what a build of this flavor, mode and signature must carry: the fuses, and the entitlements of each signed program
    const [flavor, mode, sign] = (arg || "team:release:developer-id").split(":");
    if (!["adhoc", "developer-id"].includes(sign)) throw new Error(`plan ${arg}: <flavor>:<mode>:adhoc|developer-id`);
    process.stdout.write(JSON.stringify({ fuses: fuses({ flavor, mode, sign }), entitlements: SIGNED_WITH,
      reasons: ENTITLEMENTS, name: NAME, scheme: SCHEME, min_macos: MIN_MACOS }) + "\n");
  } else {
    process.stderr.write("usage: package.mjs package <job.json> | fuses <Hub.app> | plan <flavor>:<mode>:<sign>\n");
    process.exit(2);
  }
}

// run as a script (not imported by a test): the real paths compared — on a Mac the temporary folder is a link
// (/var → /private/var), and the module's URL names the real one
if (process.argv[1] && fileURLToPath(import.meta.url) === fs.realpathSync(process.argv[1])) {
  main(process.argv.slice(2)).catch((e) => {
    process.stderr.write(`package.mjs: ${e && e.stack || e}\n`);
    process.exit(1);
  });
}
