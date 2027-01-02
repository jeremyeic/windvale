#!/usr/bin/env python3
"""Build the standalone site from the single source file.
Writes the site next to this script (GitHub Pages serves the repo root): index.html, sw.js, manifest.webmanifest,
icons and README.md. The cache name in sw.js changes on every build so phones pick up new versions. Icons need Pillow."""
import hashlib, json, os, sys, time
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'src'))
from icon_art import draw_icon

SRC = os.path.join(ROOT, 'src', 'windvale.src.html')
OUT = ROOT
src = open(SRC, encoding='utf-8').read()
for name in ('ENGINE', 'GEO', 'PROTO', 'NET', 'WORLD', 'ART', 'UI'):
    assert f'/*@@{name}-BEGIN@@*/' in src and f'/*@@{name}-END@@*/' in src, f'missing {name} markers'
digest = hashlib.sha256(src.encode()).hexdigest()[:8]
version = os.environ.get('WV_VERSION') or time.strftime('%Y%m%d-%H%M') + '-' + digest
open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8').write(src.replace('@@VERSION@@', version))

LIB = 'https://cdn.jsdelivr.net/npm/ggwave@0.4.0/ggwave.js'
FONTS = 'https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,600;9..144,800&family=Nunito:wght@500;600;700;800;900&display=swap'
sw = f"""// Windvale service worker. Pages: network first (so updates arrive). Everything else: cache first. The relay is never cached.
const CACHE = 'windvale-{version}';
const EXTRA = ['{LIB}', '{FONTS}'];
const CORE = ['./', 'index.html', 'three.module.min.js', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];
self.addEventListener('install', e => {{
  e.waitUntil(caches.open(CACHE).then(async c => {{
    await c.addAll(CORE);
    for (const u of EXTRA) {{ try {{ const r = await fetch(u, {{mode: 'cors'}}); if (r.ok) await c.put(u, r); }} catch (_) {{}} }}
  }}).then(() => self.skipWaiting()));
}});
self.addEventListener('activate', e => {{
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
}});
self.addEventListener('fetch', e => {{
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.hostname.endsWith('ntfy.sh') || url.hostname.startsWith('game-relay.')) return;   // live relay and alerts: never cache
  if (req.mode === 'navigate') {{
    e.respondWith(fetch(req).then(r => {{ if (r.ok) {{ const copy = r.clone(); caches.open(CACHE).then(c => c.put('index.html', copy)); }} return r; }})
      .catch(() => caches.match('index.html', {{ignoreSearch: true}})));
    return;
  }}
  e.respondWith(caches.open(CACHE).then(async c => {{
    const hit = await c.match(req, {{ignoreSearch: url.origin === location.origin}});
    if (hit) return hit;
    try {{ const r = await fetch(req); if (r.ok || r.type === 'opaque') c.put(req, r.clone()); return r; }}
    catch (_) {{ return url.origin === location.origin ? c.match('index.html') : Response.error(); }}
  }}));
}});
"""
open(os.path.join(OUT, 'sw.js'), 'w').write(sw)

manifest = {
    "name": "Windvale", "short_name": "Windvale",
    "description": "A tile-laying game for two to five players on a floating island of villages, paths, shrines and meadows. One phone, several phones online, or two phones by sound.",
    "start_url": "./", "scope": "./", "display": "standalone", "orientation": "any",
    "background_color": "#a8d8f0", "theme_color": "#a8d8f0",
    "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}
open(os.path.join(OUT, 'manifest.webmanifest'), 'w').write(json.dumps(manifest, indent=2) + '\n')

for name, size in (('icon-512.png', 512), ('icon-192.png', 192), ('apple-touch-icon.png', 180)):
    draw_icon(size).save(os.path.join(OUT, name), optimize=True)

readme = f"""# Windvale

A tile-laying game for two to five players on phones and desktops, set on a little floating island drawn in 3D.
Each turn you draw a land tile, turn it and set it beside the others so every edge matches: villages to villages,
paths to paths, meadows to meadows. Then you may send one of your seven wanderers to settle a feature on that tile.
Finished villages, paths and shrines score at once and send the wanderer home. At the end, unfinished features
score less and meadows score for every finished village they touch. Most points wins.

**Play:** https://jeremyeic.github.io/windvale/

![A walled village on the island](screenshots/world-village.png)
![Phone screens](screenshots/phone-screens.png)

Windvale uses the familiar tile-laying mechanics of the genre, with original names, text, art and 3D world.

Zoom all the way in and look around: villagers go about their lives (shopping, fetching water, visiting neighbours,
chatting, tripping over and now and then proposing), sheep, cows, hens and ducks go about their day (lambs
skip, rams butt heads, a sheepdog fetches strays back), horse and donkey carts trundle along the roads (now and then a
wheel comes off, a horse bolts or a donkey refuses to budge), and the island hides a few small surprises for sharp eyes.

## Ways to play
- **Players:** pick 2, 3, 4 or 5 on the home screen. Everyone draws from one shared stack of tiles and has seven wanderers.
- **Expansions** (each can be switched off on the home screen; all on by default):
  *The Brook* (a stream from a spring to a mill pond, laid first), *The Hermit* (herb gardens and a hermit you can
  call home early), *Taverns and Great Halls* (bigger scores if finished, and a tall wanderer that counts as two) and
  *Market and Mason* (honey, wool and apples for whoever finishes a village, a mason who earns extra turns, a goat that
  fattens a meadow). With all of them off it is the plain 72-tile game.
- **One phone:** *Pass and play*. A pass-the-phone screen shows a short recap of the last turn. With two players you
  can flip the board for the other player.
- **Phones online:** one phone taps *Host online* and shares the 5-character code; each other player taps
  *Join or resume* and types it, and takes the next open seat. Moves travel through the game relay, a small
  Cloudflare Worker (`relay/` in the Games folder). No accounts.
- **Resume with the code:** on any phone or computer, *Join or resume* with the game's code rebuilds the game from the
  relay and asks which player you are (if it can't tell). This also moves a pass-and-play game to another device:
  menu → *Continue on another device*.
- **A table device:** any extra tablet, computer or phone can show the game: *Use this device as the table*, then the game's
  code. It takes no seat. It shows the island with a big card for every player, and since nothing in Windvale is secret, the
  player to move can place the tile there or on their own phone, whichever is handier. If two devices play the same turn, the
  first one counts, everywhere.
- **Two phones by sound** (two-player games): *Host by sound* / *Join by sound*. Moves are sent as short chirps from speaker to
  microphone using [ggwave](https://github.com/ggerganov/ggwave). No internet needed. Ultrasonic by default
  (near-silent); audible modes if ultrasonic misses. A small ↻ button re-chirps the last move.
- **Game check:** the Connection sheet shows a 4-letter code for the current game state and the move number. Every
  phone should match; if they don't, a warning appears with *Resend*.
- **Turn alerts:** turn on in Connection (or Options on the home screen), subscribe to the shown topic in the free
  [ntfy app](https://ntfy.sh), and the phone before yours pushes a notification when it passes the turn to you (not when
  you already have the game open in front of you). Tapping it reopens that game in the browser and quietly catches up.
- Switch modes anytime from the menu: internet or sound on/off, one phone (the other watches live) and back, or
  upgrade a pass-and-play game to two phones.
- **Graphics:** *Lush* or *Simple* in the menu. If the island runs slowly on a device, Windvale switches to Simple
  once by itself and says so.
- **Controls:** tap a glowing square to try the tile there, tap again (or the arrows) to turn it. Drag to look around,
  pinch or scroll to zoom, twist two fingers to turn the view and slide two fingers up or down to tilt it (right-drag
  turns with a mouse; a Mac trackpad twists in Safari). On a keyboard: R turns, Enter places, Esc steps back.

## How sync works
Every phone builds the same game from a seed derived from the game code, then replays the same short move codes.
Each move message (at most 16 characters) carries the game code, the move number and a checksum of the resulting
state. Online, a phone also posts a compact snapshot of the whole move list so a newcomer can rebuild the game.
Every device reads one log of messages in the same order, and the first move in it that fits counts (the SYNC block,
shared with the other games; its header explains the rest, such as moving a game between online and nearby play). The
snapshot only ever tells who plays, or fills in for a log the relay has forgotten; it never replaces moves.

The relay (https://game-relay.jeremyeichhorn.workers.dev) keeps a game's moves for 30 days after its last one, with no
daily limit. Turn alerts still go through ntfy.sh, which allows about 250 a day per network. After a longer break, the
phone that still has the game should open it (it re-posts the snapshot) or tap *Resend everything*.

## Development
Everything lives in one file, `src/windvale.src.html`, split into marked sections
(`/*@@ENGINE-BEGIN@@*/` ... `/*@@UI-END@@*/`): ENGINE (rules), GEO (tile geometry), PROTO (messages), NET (relay and
sound), WORLD (three.js island), ART (painted 2D pictures) and UI. `python3 build.py` (needs Pillow) writes the site
files next to it. Tests: `python3 tests/run_engine.py` (rules engine, macOS jsc), `tests/e2e.py` (Playwright,
simulated phones) and `tests/rest.py` (the picture slows down and rests when nobody plays, and wakes again). three.js r170 is vendored as `three.module.min.js` (MIT, see THREE-LICENSE.txt).

Build: {version}
"""
open(os.path.join(OUT, 'README.md'), 'w').write(readme)
open(os.path.join(OUT, '.gitignore'), 'w').write('__pycache__/\n*.pyc\n.DS_Store\ntests/out/\n')
print('built', version, {f: os.path.getsize(os.path.join(OUT, f)) for f in sorted(os.listdir(OUT)) if os.path.isfile(os.path.join(OUT, f))})
