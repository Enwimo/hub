"""The site demo: the hub's own page on invented data, recorded by the real core and played back in a browser with no
server (spec d3646897). `tools/site_demo.py` builds it; this package holds its parts:

- stand.py  — a stand hub: the core over a host whose sessions are only names, its page server, invented data;
- proxy.py  — a recording proxy between the browser and a stand: every request, the stream as whole sections;
- scenes.py — the story: the stand's events and the clicks of each scene of the tour;
- record.py — runs the stands, the browser and the scenes, and writes the recording;
- clean.py  — what the recording may not carry (the account pool, addresses, this machine's names);
- bundle.py — the folder that goes to the site: the page's files, index.html per language, the pack, the player;
- web/      — the player (player.js) and the tour (tour.js, tour.css) that run in the visitor's browser."""
