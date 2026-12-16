# Hub — the desktop app

A window over the hub's own page on `127.0.0.1`, with the Mac's own behaviour around it and the install without a
terminal (below). It updates itself from the project's GitHub releases (`src/update.mjs`: the pre-releases
`desktop-vX.Y.Z`, read every six hours; Squirrel.Mac replaces a Developer ID app in place, an ad hoc one opens the new
`.dmg` in the browser) and sends nothing else anywhere. The hub lives without it: its service, sessions and Telegram run with
every window closed or the app gone. It is not a second server and holds no state of the hub.

## On a Mac (`src/platform/darwin.mjs`)

What decides is in plain modules with their own tests (`menus`, `contextmenu`, `waiting`, `shortcut`, `settings`,
`hubcmd`, `ui`); `darwin.mjs` only puts it on the screen. `win32.mjs` and `linux.mjs` are empty until their slices.

- **Menu bar:** the app (About with the hub's version, Hub settings ⌘, , App settings, Quit), Edit (⌘C and ⌘V work
  only because the menu is there; find ⌘F ⌘G ⇧⌘G), View, Server, Window (the hubs' windows), Help. The developer tools
  only by ⌥⌘I. The Server menu (named by what it holds: the app's own menu is "Hub") acts on the hub whose window is in front: restart, turn off, turn on — the hub's own
  command (`hub`, `hub-<name>`), never launchctl; "Open in the browser" only for a hub that has just proved itself.
- **Context menu** of a hub's window: cut, copy, paste, spelling, open a link in the browser (only what
  `policy.externalOk` lets out), copy a link or an image, save an image from the hub.
- **Find** ⌘F: a bar over the window (`webContents.findInPage`), its own contents with a narrow preload.
- **The number:** the page writes "(N) name" in its title while N questions wait; the app reads it (it adds nothing of its
  own) — on the Dock icon and beside the menu bar icon. The icon is a template (it takes the menu bar's tint).
- **Dock only with a window:** no window shown — the app is `accessory`, out of the Dock; the menu bar icon is its door.
- **Global shortcut** ⌥⇧Space shows or hides the main hub's window; a key another app holds is said so in the settings.
- **Open at login** (on by default in an installed app): the app starts with its windows hidden, the pages loaded.
- **⌘Q** once asks, with "don't show again", and says the hub goes on running; a logout is never held up.
- **App settings** (`hubapp://settings`): the shortcut, open at login, keep the hub ready in the background. Its
  window and the find bar have a preload of a few calls through `contextBridge`; the main process answers only the
  contents it made, top frame, on the screen's own host (`ui.senderOk`), and checks every value again. A hub's window
  still has no preload and no IPC.

## First run, the service, removal (`src/install.mjs`)

- **No hub on the machine** (no launchd agent, no `~/.hub-core`, nothing in the registry): the install screen
  (`hubapp://setup`, its own preload) runs the line's `install.sh` of this release — `Contents/Resources/install/` in a
  built app, `deploy/oneline/install.sh` in a checkout — with `/bin/bash … --from-app <the app>`, reading its course from
  fd 3: the steps, the bar with the megabytes and the time left; a failure in words with "Try again" and the install
  log. The app carries none of git, Claude Code, Chrome or ffmpeg (the owner's decision on their licenses): right after
  the environment the screen shows git downloading (the environment's installer, from GitHub), after the hub's first
  start Claude Code and Chrome for the agents (from Anthropic and Google), each with its megabytes. No network for git:
  "No network", nothing of the hub installed yet, "Try again". No network for the other two: the hub is installed —
  "Try again" starts the downloads, "Open the hub" takes its window and its page goes on with them. Nothing is asked.
  Done — the hub's window takes its place; the sign-in is on the page's own setup bar. Started at login it installs
  nothing; right after the last hub was removed it waits for a press.
- **A check build** (`desktop.py --only-hub <name>`, tried on a person's own Mac) sees only its hubs and installs only
  its own one instance on the same screen (`install.sh … --instance <name>`): never a main hub, never another hub's
  folder or command.
- **The main hub's folder without its service:** its window offers Repair (the same install for that folder). **A
  service that has not brought the hub up for two minutes:** its log and Start the hub (`hub on`).
- **The link with the service:** a hub that proves itself gets `<state>/desktop.json` `{"bundle_id","path"}` (0600),
  and when it changed, `install.sh --from-app --associate` puts the app's identifier into the agent's file (only the
  file: launchd reads it at the next sign-in). A checkout's run links nothing: it is not the app people have.
- **Server → Remove the hub…:** a sheet with "and all of the hub's data" (with it, a second one), then
  `hub uninstall --yes [--purge]` of that hub; the app forgets its window, place and link. With no other hub left it
  offers to move itself and its own data to the Trash.

## What it trusts and what it refuses

- **No bridge.** A hub's window has no Node, no preload and no IPC; the renderer is sandboxed with context isolation.
  A plugin of the page can do in the window exactly what it can do in a browser tab.
- **Our hub, on every answer.** The app asks `GET /api/app/hello?nonce=…` and every request to the hub carries
  `X-Hub-Nonce`; the hub answers with `HMAC-SHA256(<state>/page-local token, "<nonce>:<port>")` (`hello.proof`, the
  `X-Hub-Proof` header), the port being the one the request went to — the page and "Files" share the token, so a proof
  of one cannot pass for the other. An answer without the right proof is dropped and the window says another program
  answers on the port: a process of another account that took the port cannot read the token. A hub with no hello
  gets "update the hub", never "open in the browser": the browser would hand whatever listens there the hub's cookie.
- **Loopback is the hub's or nothing.** Requests to any other port of `127.0.0.1`, `localhost` or `[::1]` are cancelled:
  the hub's cookies are bound to the host, not the port.
- **Navigation.** The window stays on the hub's page and its "Files"; other `http`, `https` and `mailto` addresses go to
  the default browser; anything else goes nowhere. `window.open` of the hub is a child window with the same settings;
  an empty one (the "Sign in" button opens it and sets its address later) is never shown, its first address goes to the
  browser.
- **Permissions.** The hub's main frame only: the microphone for sound, notifications, writing to the clipboard. The
  screen goes its own way, below.
- **Recording the screen** (`screenshare.mjs`, `appui.mjs`, `screencap.mjs`): `getDisplayMedia` skips the permission handlers
  and the system's picker cannot tell which frame asks, so the app asks itself (`setDisplayMediaRequestHandler`). Only the
  hub's main frame is heard (a nested frame, another origin, no video asked — refused). The person picks a screen or a window in the
  app's own sheet (`hubapp://screenpick`, thumbnails from `desktopCapturer`; the picker's own window is not offered); the page
  gets that one source, video only — never the sound of the computer. The first ask is macOS's own question, "Screen
  Recording", to Hub.app; refused (or never answered), the sheet says so, names the pane of System Settings and opens it
  ("quit and open Hub again": macOS applies the right to a new start). A reload of the page, a closed sheet, Cancel — a no.
  A plugin such as video-feedback calls plain `getDisplayMedia` from the page's main frame.
- **Content policy.** The page's top document gets the app's policy (`src/csp.mjs`): scripts only from the page
  itself plus its own inline ones by the hashes the hub names (`X-Hub-Script-Hashes`), no eval, network only to the
  page and its "Files", images from anywhere over https. The hub sends no policy itself, so the page in a browser is
  unchanged. A violation is reported to `/api/app/csp`, which the app takes for itself and writes to its log.
  `tests/test_desktop.py PageUnderPolicy` walks the real page under it.
- **Links.** `icons8-hub://open[?hub=<name>][&to=s/<session>[/qN]|settings|files][&ack=<32 hex>]` navigates and does
  nothing else; anything odd in it refuses it whole.

Electron's [security checklist](https://www.electronjs.org/docs/latest/tutorial/security) is followed item by item;
the fuses and the entitlements of a built app are in `build/fuses.mjs`.

## Run and test

```sh
cd desktop
npm run setup                     # npm ci without install scripts, then Electron's own download (checked by its sums)
node_modules/.bin/electron .      # a window for every hub of this machine
npm test                          # the main process's decisions, Node only
xvfb-run -a npm run e2e           # the real Electron against a stand-in hub (Linux; a Mac runs it on its screen)
```

`e2e/native.e2e.mjs` runs the Mac's file on Linux too (`HUB_DESKTOP_PLATFORM=darwin`, ignored by a built app) and reads what
it put on the screen from `globalThis.__hubDesktop` (`HUB_DESKTOP_E2E=1`); what needs a real Mac screen (the menu bar as
macOS draws it, the Dock, the menu bar icon, the login item, the sheet) is walked by hand from the slice's list.

`tools/test.py tests.test_desktop` runs both (e2e only when Electron is installed and a display is there). On Linux the
e2e passes `--no-sandbox`: Chromium's OS sandbox needs unprivileged user namespaces, which Ubuntu closes; Electron's own
renderer sandbox stays on and is checked.

The texts are the `app.*` keys of the core's catalogs (`i18n/`); a built app carries a copy of them.

## Build

```sh
python3 tools/package/desktop.py --out DIR                          # ad hoc, Apple Silicon and Intel (a Mac): a stand's
python3 tools/package/desktop.py --out DIR --assemble-only --arch arm64   # any OS: assembled and checked, unsigned
python3 tools/package/desktop.py check DIR/…/Hub.app                # every check of a built app again

# the release: one build, the open hub's, signed with the Developer ID on the Mac that holds the certificate
python3 tools/package/desktop.py kit --out KIT --team <TEAM> --pages <open pages> --seed-from <factory --flavor open>
python3 KIT/sign.py KIT --notary-profile <profile>                  # on that Mac: sign, notarize, staple, check
python3 tools/package/desktop.py finish KIT --team <TEAM> --out DIR # checked against KIT.receipt.json: .dmg, zip, feed
python3 tools/package/upload.py icons8/hub desktop-vX.Y.Z DIR/Hub-X.Y.Z-* --prerelease --send   # on the owner's word
```

`KIT/sign.py` is `tools/package/desktop_sign.py` itself — the stdlib alone, nothing else of the repository is needed on
the Mac that signs. A Mac that holds the certificate and an App Store Connect key can build and sign in one go
(`--sign developer-id`, the signing settings below).

The build takes `desktop/` as the lock pins it (`npm ci --ignore-scripts`), Electron's zip for macOS by the sum the
locked `electron` package names, assembles `Hub.app` with `@electron/packager` (`build/package.mjs`), flips the fuses
of `build/fuses.mjs`, signs every program from the inside out with exactly the entitlements of `SIGNED_WITH`, and makes
the update's zip and the `.dmg`. Each step is checked before the next (`tools/package/desktop.py` names them all); a
size over `build/budget.json` stops a release. The Developer ID's settings live outside the repository
(`~/.config/hub-core/sign-mac.json`); without them `--sign developer-id` is refused and names what it needs. The app is
published on the project's GitHub releases only, never on a delivery server: that one serves the one-line install
alone.
