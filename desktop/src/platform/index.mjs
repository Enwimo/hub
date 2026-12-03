// Which platform file the app runs with (spec §14): what is of one OS only lives in its own file — darwin.mjs (the menu
// bar, Dock, menu bar icon, login item, quit sheet), win32.mjs and linux.mjs (empty until their slices). Pure: the
// caller imports the file by the name this gives.
export const NAMES = Object.freeze(["darwin", "win32", "linux"]);

// the Mac's file can be asked for on another OS by the app's own e2e (HUB_DESKTOP_PLATFORM=darwin): a built app never
// takes it from the environment
export function choose(platform = process.platform, env = process.env, packaged = false) {
  if (!packaged && env.HUB_DESKTOP_PLATFORM === "darwin") return "darwin";
  return NAMES.includes(platform) ? platform : "linux";
}
