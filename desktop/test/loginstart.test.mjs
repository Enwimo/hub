import assert from "node:assert/strict";
import { test } from "node:test";

import * as loginstart from "../src/loginstart.mjs";

// the login screen came up at 09:00:01 and stood until the person signed in at 09:07:40 (loginwindow is the screen's)
const PS = [
  "    0 Thu Dec  3 08:59:58 2026 /sbin/launchd",
  "  501 Thu Dec  3 09:00:01 2026 /System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow",
  "  501 Thu Dec  3 09:07:41 2026 /System/Library/CoreServices/Dock.app/Contents/MacOS/Dock",
  "  501 Thu Dec  3 09:07:40 2026 /System/Library/CoreServices/SystemUIServer.app/Contents/MacOS/SystemUIServer",
  "  501 Thu Dec  3 09:07:42 2026 /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder",
  "  502 Thu Dec  3 11:30:00 2026 /System/Library/CoreServices/Dock.app/Contents/MacOS/Dock",
  "  501 Thu Dec  3 09:07:51 2026 /Applications/Hub.app/Contents/MacOS/Hub",
  "  501 Thu Dec  3 12:00:00 2026 /Users/x/bin/MyDock",
  "garbage",
].join("\n");
const SIGNED_IN = Date.parse("Thu Dec 3 09:07:40 2026");

test("the moment of the sign-in: this account's Dock, Finder, SystemUIServer — not the login screen, not another account", () => {
  assert.equal(loginstart.sessionStart(PS, 501), SIGNED_IN);
  assert.equal(loginstart.sessionStart(PS, 502), Date.parse("Thu Dec 3 11:30:00 2026"));
  assert.equal(loginstart.sessionStart(PS, 777), null);
  assert.equal(loginstart.sessionStart("", 501), null);
  // the Dock restarted in the afternoon: the others still say when the person signed in
  const later = PS.replace("Thu Dec  3 09:07:41 2026 /System/Library/CoreServices/Dock", "Thu Dec  3 15:10:00 2026 /System/Library/CoreServices/Dock");
  assert.equal(loginstart.sessionStart(later, 501), SIGNED_IN);
});

test("started by the login: Electron's mark when it has one; on macOS 13+ without it, open at login and the first minutes", () => {
  const appStart = Date.parse("Thu Dec 3 09:07:51 2026");
  const session = loginstart.sessionStart(PS, 501);
  // SMAppService's login item after 7 minutes at the login screen: wasOpenedAtLogin false, 11 s after the sign-in
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart, session }), true);
  // the same, later in the day: the person opened it
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session + 3 * 3600e3, session }), false);
  // the login item off (in the app or in System Settings): the login does not start it
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: false, appStart, session }), false);
  // a login item a moment ahead of the Dock still counts; long before this session, no guess
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session - 2000, session }), true);
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session - 60000, session }), false);
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart, session: null }), false);
  // the mark, where Electron has it, decides
  assert.equal(loginstart.fromLogin({ reported: true, openAtLogin: false, appStart: 0, session: null }), true);
  assert.equal(loginstart.WINDOW_MS, 120000);
});
