// The hub's real page under the app's content policy (desktop/src/csp.mjs), with nothing else of the app: no hello,
// no proof — the page server of a test (tests/test_desktop.py) does not sign. A sandboxed window loads HUB_PAGE, the
// policy goes on its documents, every violation report is kept in globalThis.__reports for the driver to read.
import { app, BrowserWindow, session } from "electron";

import * as csp from "../../src/csp.mjs";

app.enableSandbox();
globalThis.__reports = [];

app.whenReady().then(() => {
  const page = new URL(process.env.HUB_PAGE);
  const entry = { web: page.origin, files: process.env.HUB_FILES || null };
  const ses = session.fromPartition("csp-harness");
  ses.webRequest.onBeforeRequest((details, callback) => {
    const u = new URL(details.url);
    if (details.method === "POST" && u.origin === page.origin && u.pathname === csp.REPORT) {
      const body = (details.uploadData || []).map((d) => (d.bytes ? Buffer.from(d.bytes).toString("utf8") : "")).join("");
      globalThis.__reports.push(csp.violation(body));
      return callback({ cancel: true });
    }
    callback({});
  });
  // as the app does it (hubwindow): the page's top document, whole (no 304), with the policy made from its hashes
  const top = (d) => d.resourceType === "mainFrame" && new URL(d.url).origin === page.origin;
  ses.webRequest.onBeforeSendHeaders((d, callback) => callback({ requestHeaders: top(d) ? csp.whole(d.requestHeaders) : d.requestHeaders }));
  ses.webRequest.onHeadersReceived((d, callback) => callback(top(d) ? { responseHeaders: csp.withPolicy(d.responseHeaders, entry) } : {}));
  const win = new BrowserWindow({ width: 1300, height: 900, show: false,
    webPreferences: { session: ses, sandbox: true, contextIsolation: true, nodeIntegration: false } });
  win.loadURL(page.href);
});
