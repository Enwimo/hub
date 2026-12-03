# Hub — the desktop app

A window over the hub's own page on `127.0.0.1`: the menu bar, the Dock, notifications and an install without a
terminal come later (slices D3–D6). The hub lives without it: its service, sessions and Telegram run with every window
closed or the app gone. It is not a second server and holds no state of the hub.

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
  screen is refused in the window (a plugin that records it works in a browser).
- **Content policy.** The page's top document gets the app's policy (`src/csp.mjs`): scripts only from the page
  itself plus its own inline ones by the hashes the hub names (`X-Hub-Script-Hashes`), no eval, network only to the
  page and its "Files", images from anywhere over https. The hub sends no policy itself, so the page in a browser is
  unchanged. A violation is reported to `/api/app/csp`, which the app takes for itself and writes to its log.
  `tests/test_desktop.py PageUnderPolicy` walks the real page under it.
- **Links.** `agentshub://open[?hub=<name>][&to=s/<session>[/qN]|settings|files][&ack=<32 hex>]` navigates and does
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

`tools/test.py tests.test_desktop` runs both (e2e only when Electron is installed and a display is there). On Linux the
e2e passes `--no-sandbox`: Chromium's OS sandbox needs unprivileged user namespaces, which Ubuntu closes; Electron's own
renderer sandbox stays on and is checked.

The texts are the `app.*` keys of the core's catalogs (`i18n/`); a built app carries a copy of them.

## Build

```sh
python3 tools/package/desktop.py --out DIR                          # ad hoc, Apple Silicon and Intel (a Mac)
python3 tools/package/desktop.py --out DIR --sign developer-id      # signed, notarized, stapled (the signing settings)
python3 tools/package/desktop.py --out DIR --assemble-only --arch arm64   # any OS: assembled and checked, unsigned
python3 tools/package/desktop.py check DIR/…/Hub.app                # every check of a built app again
```

The build takes `desktop/` as the lock pins it (`npm ci --ignore-scripts`), Electron's zip for macOS by the sum the
locked `electron` package names, assembles `Hub.app` with `@electron/packager` (`build/package.mjs`), flips the fuses
of `build/fuses.mjs`, signs every program from the inside out with exactly the entitlements of `SIGNED_WITH`, and makes
the update's zip and the `.dmg`. Each step is checked before the next (`tools/package/desktop.py` names them all); a
size over `build/budget.json` stops a release. The Developer ID's settings live outside the repository
(`~/.config/hub-core/sign-mac.json`); without them `--sign developer-id` is refused and names what it needs. The team's
notarized build goes to the delivery server with `upload.py <server> desktop <sheet>`; people get it by the link
`/i/<key>/Hub-mac-arm64.dmg` (or `-mac-x64`), the same from release to release.
