import assert from "node:assert/strict";
import { test } from "node:test";

import * as loginstart from "../src/loginstart.mjs";

const PS = [
  "    0 Thu Dec  3 08:59:58 2026 /sbin/launchd",
  "    0 Thu Dec  3 09:00:01 2026 /System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow",
  "  501 Thu Dec  3 09:00:20 2026 /System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow",
  "  502 Thu Dec  3 11:30:00 2026 /System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow",
  "  501 Thu Dec  3 09:00:31 2026 /Applications/Hub.app/Contents/MacOS/Hub",
  "  501 Thu Dec  3 12:00:00 2026 /Users/x/bin/not-loginwindow",
  "garbage",
].join("\n");

test("the session's start: this account's loginwindow, not another account's, not a program of a like name", () => {
  assert.equal(loginstart.sessionStart(PS, 501), Date.parse("Thu Dec 3 09:00:20 2026"));
  assert.equal(loginstart.sessionStart(PS, 502), Date.parse("Thu Dec 3 11:30:00 2026"));
  assert.equal(loginstart.sessionStart(PS, 777), null);
  assert.equal(loginstart.sessionStart("", 501), null);
  // a sign-out and a sign-in again (or a switch back): the latest of this account's
  const twice = `${PS}\n  501 Thu Dec  3 13:00:05 2026 /System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow`;
  assert.equal(loginstart.sessionStart(twice, 501), Date.parse("Thu Dec 3 13:00:05 2026"));
});

test("started by the login: Electron's mark when it has one; on macOS 13+ without it, open at login and the first minutes", () => {
  const session = Date.parse("Thu Dec 3 09:00:20 2026");
  // SMAppService's login item: wasOpenedAtLogin says false, the app came 11 s after the session began
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session + 11000, session }), true);
  // the same, later in the day: the person opened it
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session + 3 * 3600e3, session }), false);
  // "open at login" off: the login does not start it, whenever it starts
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: false, appStart: session + 5000, session }), false);
  // a start before this session (a clock or a ps that does not fit): no guess
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session - 1000, session }), false);
  assert.equal(loginstart.fromLogin({ reported: false, openAtLogin: true, appStart: session + 1000, session: null }), false);
  // the mark, where Electron has it, decides
  assert.equal(loginstart.fromLogin({ reported: true, openAtLogin: false, appStart: 0, session: null }), true);
  assert.equal(loginstart.WINDOW_MS, 120000);
});
