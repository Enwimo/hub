// The "New" line holds the feed window after a session is opened with unread. The hold outlives the growth of what is already in
// the feed (images, backfill, layout) and ends when the owner takes the scroll (main.js release) or, once the new has been seen,
// when a row newer than everything seen arrives (the render of the snapshot that brings it, or the resize that follows).
import { OWN } from "./dom.js";

const NEAR = 24;   // px to the bottom that count as "at the end" (the same as main.js)
const seq = (n) => parseInt(n.dataset.key, 10);

// the newest row in the feed by its key (seq + kind): rows lie by delivery time, so not the last one in the document
export const newest = (f) => Math.max(0, ...[...(f?.querySelectorAll(`[data-key]${OWN}`) || [])].map(seq).filter((k) => k >= 0));

// Ends the hold when a row newer than the one seen has come. Returns 0 when it did not (the caller decides as usual), 1 when it
// ended and the feed follows the end, -1 when it ended and the feed stays: the reader is not at the end now (the live position,
// without what the snapshot brought — what is already shown may have grown since the new was seen) or the unread with the new
// rows no longer fits the window: the "New" line stays where it is.
// `same` — the feed is the node that was on the page: a feed built anew has no live position (its scroll is at the top), the hold stays.
export function endHold(f, m, same = true) {
  if (!same || !m?.hold || m.top == null) return 0;
  const rows = [...f.querySelectorAll(`[data-key]${OWN}`)].filter((n) => seq(n) > m.top);
  if (!rows.length) return 0;
  m.hold = false;
  const line = f.querySelector(".row.newdiv"), fr = f.getBoundingClientRect();
  // what the snapshot brought is everything after the last row that was seen (the new keyed rows and keyless ones, a "working" row):
  // the gap is measured without it
  const old = rows[0].previousElementSibling || rows[0], end = f.firstElementChild.lastElementChild || rows.at(-1);
  const gap = f.scrollHeight - f.scrollTop - f.clientHeight - (end.getBoundingClientRect().bottom - old.getBoundingClientRect().bottom);
  const fits = !line || line.getBoundingClientRect().top - fr.top + f.scrollTop >= f.scrollHeight - f.clientHeight;
  return (f.__pinned = gap < NEAR && fits) ? 1 : -1;
}

// whether the mark still holds the window (the resize observer of the feed asks after the render has had its turn)
export function stillHeld(f, m) {
  endHold(f, m);
  return !!m?.hold;
}
