// The system's side of recording the screen (screenshare.mjs decides): the right the Mac gives the app, and the screens
// and windows it may offer. The app's e2e (knobs on) may set what the system says, because a Linux display has no Screen
// Recording right to take away: HUB_DESKTOP_SCREEN_ACCESS = granted | denied | not-determined; the last one is the
// system's question, which the first list answers by HUB_DESKTOP_SCREEN_ANSWER (granted, else denied).
import { desktopCapturer, systemPreferences } from "electron";

import * as share from "./screenshare.mjs";

// {access(), list(own)}: the system's word on the right; the sources minus the ids in `own`, with pictures
export function system(knobs = false, env = process.env) {
  let fake = knobs && ["granted", "denied", "not-determined"].includes(env.HUB_DESKTOP_SCREEN_ACCESS) ? env.HUB_DESKTOP_SCREEN_ACCESS : null;
  const answer = env.HUB_DESKTOP_SCREEN_ANSWER === "granted" ? "granted" : "denied";
  return {
    access() {
      if (fake) return fake;
      try {
        return systemPreferences.getMediaAccessStatus("screen");
      } catch {
        return "unknown";   // an OS with no such right: the list decides
      }
    },
    async list(own = []) {
      if (fake === "not-determined") fake = answer;
      if (fake === "denied") return [];
      const raw = await desktopCapturer.getSources({ types: ["screen", "window"], thumbnailSize: share.THUMB, fetchWindowIcons: false });
      return share.describe(raw, own);
    },
  };
}
