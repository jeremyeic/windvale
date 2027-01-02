# Windvale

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

Build: 20270101-2252-df09bda0
