// Which platform file the app runs with (spec §14): what is of one OS only lives in its own file — darwin.mjs (the menu
// bar, Dock, menu bar icon, login item, quit sheet), win32.mjs and linux.mjs (empty until their slices). Pure: the
// caller imports the file by the name this gives.
import fs from "node:fs";
import path from "node:path";

export const NAMES = Object.freeze(["darwin", "win32", "linux"]);

// the hubs a check build may see (tools/package/desktop.py --only-hub writes "hubBuild": {"only": [names]}): a build
// made to be tried on a machine with other hubs (a person's own) neither reads nor asks them; null — every hub
export function buildOnly(root, read = (f) => fs.readFileSync(f, "utf8")) {
  try {
    const only = JSON.parse(read(path.join(root, "package.json"))).hubBuild?.only;
    return Array.isArray(only) ? onlyOf(only) : null;   // the build writes a list, never words
  } catch {
    return null;
  }
}

// a list of hub names (an array, or the comma-separated words of a checkout's HUB_DESKTOP_ONLY) or null: any word that is
// not a hub's name refuses the whole list
export function onlyOf(only) {
  const list = typeof only === "string" ? only.split(",").map((n) => n.trim()).filter(Boolean) : only;
  return Array.isArray(list) && list.length && list.every((n) => typeof n === "string" && /^[a-z][a-z0-9-]{0,31}$/.test(n))
    ? list : null;
}

// the hub the app installs on a machine with none of its hubs: the main one; a check build made for one instance of its
// own — that instance (install.sh --instance), so a check walks the real first run and never puts a main hub on a
// person's machine; null — none (a check build for several instances: they are put in place by hand)
export function installs(only, main = "main") {
  if (!only || only.includes(main)) return main;
  return only.length === 1 ? only[0] : null;
}

// a check build's own data folder (under the system's app data): one per set of hubs, so check builds for different
// hubs run side by side and none shares a person's own Hub's data or single-instance lock
export function checkFolder(only) {
  return `Hub Check ${[...only].sort().join("-")}`;
}

// the mode a built app was made in (tools/package/desktop.py writes "hubBuild": {"mode"} into its package.json):
// "release", "e2e", or null — a checkout
export function buildMode(root, read = (f) => fs.readFileSync(f, "utf8")) {
  try {
    const mode = JSON.parse(read(path.join(root, "package.json"))).hubBuild?.mode;
    return mode === "release" || mode === "e2e" ? mode : null;
  } catch {
    return null;
  }
}

// the Mac's file can be asked for on another OS by the app's own e2e (HUB_DESKTOP_PLATFORM=darwin): a built app never
// takes it from the environment — but its e2e build (buildMode "e2e": the inspector is on, it is never published), whose
// first run the e2e walks on Linux
export function choose(platform = process.platform, env = process.env, packaged = false) {
  if (!packaged && env.HUB_DESKTOP_PLATFORM === "darwin") return "darwin";
  return NAMES.includes(platform) ? platform : "linux";
}
