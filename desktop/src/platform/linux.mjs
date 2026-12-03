// Linux (spec §14): its own slice — the package and the tray icon through StatusNotifier. Until then the window and the
// hub's page are the same as everywhere, and closing the last window quits.
export const traits = Object.freeze({ keepWarm: false });

export function install() {
  return null;
}
