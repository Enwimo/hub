// Drives the CSP harness over the hub's real page: node e2e/page-csp.mjs <page url> [<files url>] — goes through the
// page's views and prints the violation reports as JSON (an empty list: the page lives under the policy).
import path from "node:path";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const EXE = path.join(ROOT, "node_modules", "electron", "dist",
  process.platform === "darwin" ? "Electron.app/Contents/MacOS/Electron" : "electron");
const [pageUrl, filesUrl] = process.argv.slice(2);
const VIEWS = ["#/", "#/sessions", "#/settings", "#/s/maps", "#/"];

const env = { ...process.env, HUB_PAGE: pageUrl, HUB_FILES: filesUrl || "" };
delete env.ELECTRON_RUN_AS_NODE;
const app = await electron.launch({
  executablePath: EXE,
  args: [path.join(ROOT, "e2e", "csp-harness"), ...(process.platform === "linux" ? ["--no-sandbox"] : [])],
  env,
  timeout: 30000,
});
try {
  const win = await app.firstWindow();
  await win.waitForLoadState("load");
  await win.waitForTimeout(2500);
  for (const view of VIEWS) {
    await win.evaluate((h) => { location.hash = h; }, view);
    await win.waitForTimeout(1500);
  }
  await win.reload();   // the second load: the browser would revalidate (304), the app asks for it whole
  await win.waitForLoadState("load");
  await win.waitForTimeout(2000);
  const reports = await app.evaluate(() => globalThis.__reports);
  const seen = await win.evaluate(() => ({ title: document.title, nodes: document.querySelectorAll("*").length }));
  process.stdout.write(JSON.stringify({ reports, seen }));
} finally {
  await app.close();
}
