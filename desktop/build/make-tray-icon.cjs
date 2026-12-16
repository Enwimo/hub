// The menu bar's template icon (src/assets/trayTemplate*.png) from the hub's mark (the dots of the tab icon, black on
// transparent: macOS tints a template by the menu bar's look). Not part of the app: run it when the mark changes —
//   xvfb-run -a node_modules/electron/dist/electron --no-sandbox build/make-tray-icon.cjs
const { app, BrowserWindow } = require("electron");
const fs = require("fs");
const path = require("path");
const dots = [[17.42,10.69,2.05],[21.31,14.58,2.05],[19.89,19.89,2.05],[14.58,21.31,2.05],[10.69,17.42,2.05],[12.11,12.11,2.05],
[18.54,6.53,1.45],[22.93,9.07,1.45],[25.47,13.46,1.45],[25.47,18.54,1.45],[22.93,22.93,1.45],[18.54,25.47,1.45],[13.46,25.47,1.45],[9.07,22.93,1.45],[6.53,18.54,1.45],[6.53,13.46,1.45],[9.07,9.07,1.45],[13.46,6.53,1.45],
[19.44,3.15,1.1],[25.4,6.6,1.1],[28.85,12.56,1.1],[28.85,19.44,1.1],[25.4,25.4,1.1],[19.44,28.85,1.1],[12.56,28.85,1.1],[6.6,25.4,1.1],[3.15,19.44,1.1],[3.15,12.56,1.1],[6.6,6.6,1.1],[12.56,3.15,1.1]];
// a template: black on transparent; the dots a little heavier than the tab's, so they hold at 18 points
const svg = (k) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="100%" height="100%"><g fill="#000">${dots.map(([x,y,r]) => `<circle cx="${x}" cy="${y}" r="${(r*k).toFixed(2)}"/>`).join("")}</g></svg>`;
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false });
  await win.loadURL("data:text/html,<p>x");
  for (const [name, px] of [["trayTemplate", 18], ["trayTemplate@2x", 36]]) {
    const url = await win.webContents.executeJavaScript(`new Promise((res) => { const i = new Image(); i.onload = () => { const c = document.createElement("canvas"); c.width = c.height = ${px}; c.getContext("2d").drawImage(i, 0, 0, ${px}, ${px}); res(c.toDataURL("image/png")); }; i.src = "data:image/svg+xml;utf8," + encodeURIComponent(${JSON.stringify(svg(1.25))}); })`);
    fs.writeFileSync(path.join(__dirname, "..", "src", "assets", `${name}.png`), Buffer.from(url.split(",")[1], "base64"));
    console.log(name, url.length);
  }
  app.quit();
});
