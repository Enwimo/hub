// A send the phone app keeps (spec d3626933 §2.4, §2.6): no answer from the hub, the app's proxy wrote the words to the
// phone and answered "kept" (503, X-Hub-Outbox: kept); it sends them again itself when the hub answers, in the
// background too, for 10 minutes. The page follows the entry here and takes its outcome from it: the hub's own answer
// (accepted, queued, refused) or "stale" — 10 minutes with no way to the hub, nothing goes by itself, the person decides
// (so for "paused": the hub asked for the page's sign-in again).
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

// a send the app still holds and sends by itself: its outcome is not the hub's to tell yet
export const held = (e) => !!e && e.state === "waiting";

// a card's answer the app still holds for this question — sent before this page was loaded (a reload, the app brought
// back): {cid, answers}, or null; the card follows it as its own (cards.js)
export async function heldAnswer(session, rid) {
  if (!appData) return null;
  for (const e of await outbox()) {
    const b = held(e) && String(e.target).split("?")[0] === "/api/answer" ? parse(e.body) : null;
    if (b?.session === session && b.request_id === rid && b.answers && b.client_id) return { cid: b.client_id, answers: b.answers };
  }
  return null;
}

// the entry of a send whose outcome the page has taken otherwise (the hub's receipt): it goes
export const dropEntry = (e) => (e ? drop(e.id) : Promise.resolve(false));

// The outcome of a kept send, once the app has one: {receipt: accepted (seq) | queued | refused (error) | stale | paused
// | gone}. gone — the entry is not there (another tab took it, the app's store went, its list did not come): the hub is
// asked as for any send. The entry is removed once its outcome is read. stale — 10 minutes with no hub; paused — the hub
// asked for the page's sign-in again (nothing goes by itself until then): the person decides, the words go back
export async function keptOutcome(cid, wait = (ms) => new Promise((r) => setTimeout(r, ms))) {
  for (;;) {
    const e = await entryOf(cid);
    if (!e) return { receipt: "gone" };
    if (held(e)) { await wait(EVERY); continue; }
    await drop(e.id);
    if (e.state === "stale" || e.state === "paused") return { receipt: e.state };
    const data = parse(e.answer) || {};
    if (e.state === "refused") return { receipt: "refused", error: data.error };
    // queued: a message's receipt says so, a card's answer its `queued` (the core did not record it within its wait)
    return data.receipt === "queued" || data.queued === true ? { receipt: "queued" } : { receipt: "accepted", seq: data.seq };
  }
}
