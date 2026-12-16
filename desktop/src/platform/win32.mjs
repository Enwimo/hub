// Windows (spec §14): its own slice — the installer, the tray icon, the login item through the registry. Until then the
// window and the hub's page are the same as everywhere, and closing the last window quits.
export const traits = Object.freeze({ keepWarm: false });

export function install() {
  return null;
}
