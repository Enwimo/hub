// A send the phone app keeps (spec d3626933 §2.4, §2.6): no answer from the hub, the app's proxy wrote the words to the
// phone and answered "kept" (503, X-Hub-Outbox: kept); it sends them again itself when the hub answers, in the
// background too, for 10 minutes. The page follows the entry here and takes its outcome from it: the hub's own answer
// (accepted, queued, refused) or "stale" — 10 minutes with no way to the hub, nothing goes by itself, the person decides.
// Only in a window marked "AgentsHubData/1"; elsewhere a send is never "kept".
import { on as appData, outbox, drop } from "./appdata.js";

export const EVERY = 2000;   // ms between looks at the entry
const id = (cid) => "outbox." + cid;
const parse = (text) => { try { return JSON.parse(text); } catch { return null; } };

// the entry of this send in the app's outbox, or null
export async function entryOf(cid) {
  if (!appData || !cid) return null;
  return (await outbox()).find((e) => e.id === id(cid)) || null;
}

// a send the app still holds (waiting, or paused for the sign-in): its outcome is not the hub's to tell yet
export const held = (e) => !!e && (e.state === "waiting" || e.state === "paused");

// The outcome of a kept send, once the app has one: {receipt: accepted (seq) | queued | refused (error) | stale | gone}.
// gone — the entry is not there (another tab took it, the app's store went): the hub is asked as for any send. The
// entry is removed once its outcome is read (stale too: the words go back to the field, the person sends them again)
export async function keptOutcome(cid, wait = (ms) => new Promise((r) => setTimeout(r, ms))) {
  for (;;) {
    const e = await entryOf(cid);
    if (!e) return { receipt: "gone" };
    if (held(e)) { await wait(EVERY); continue; }
    await drop(e.id);
    if (e.state === "stale") return { receipt: "stale" };
    const data = parse(e.answer) || {};
    if (e.state === "refused") return { receipt: "refused", error: data.error };
    return data.receipt === "queued" ? { receipt: "queued" } : { receipt: "accepted", seq: data.seq };
  }
}
