#!/usr/bin/env python3
"""The island nobody touches must not keep drawing: it slows down after 20 seconds and rests after a minute (10 seconds behind a
sheet), and a touch, a key, a move from another device, a new size or coming back to the page wakes it, without a jump.
Whatever moves for longer than a touch keeps the picture going must be at full speed until it stands still.
Most waits are not sat out: W.rest.age(ms) makes the last touch that much older. Two of over a minute are: an online game with a table,
and devices left in the lobby, without a connection, at the final scores and new to the game ('quick' leaves these two out).
Another build: WV_SITE=/path/to/folder.   <venv>/bin/python tests/rest.py [quick]"""
import os, socket, sys, threading, time
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_relay import serve_relay
ROOT = os.environ.get('WV_SITE') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
site = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=ROOT)); site.daemon_threads = True; site.handle_error = lambda *a: None
threading.Thread(target=site.serve_forever, daemon=True).start(); relay = serve_relay(0)
URL = 'http://127.0.0.1:%d/' % site.server_address[1]
# Counts the pictures (a requestAnimationFrame that drew something), every requestAnimationFrame, how many of the island's own wait at once, and the
# pictures after which the next one was asked for straight away: that is full speed, however slow this Mac is at the moment. __rec says of every
# picture when it was, whether it was asked for straight after the one before, and whether the view or
# the tile in hand (__watch) moved in it, and whether a piece or a number was moving or tiles were still to be built.
INIT = """(() => { window.__RELAY = 'http://127.0.0.1:%d'; window.__p = window.__r = window.__loops = window.__full = 0; window.__rec = []; let last = null, soon = false; let draws = 0;
  const P = WebGL2RenderingContext.prototype; for (const k of ['drawArrays', 'drawElements', 'drawArraysInstanced', 'drawElementsInstanced']){ const o = P[k]; P[k] = function(...a){ draws++; return o.apply(this, a); }; }
  const note = full => { const W = window.__WV && window.__WV.W; if (!W) return; const c = W.cam, h = window.__watch, v = [c.tx / c.dist, c.tz / c.dist, c.yaw, c.pitch, Math.log(c.dist), h ? h.position.x : 0, h ? h.position.z : 0, h ? h.rotation.y : 0];
    const by = last ? Math.max(...v.map((x, i) => Math.abs(x - last[i]))) : 0; last = v; __rec.push([performance.now(), soon, by > .00015, W.rest ? W.rest.now().tweens + W.rest.now().pend > 0 : false]); soon = full; if (__rec.length > 4000) __rec.shift(); };
  const ra = window.requestAnimationFrame, ca = window.cancelAnimationFrame, mine = new Set();
  window.requestAnimationFrame = f => { __r++; const id = ra.call(window, t => { mine.delete(id); const n = draws; f(t); if (draws > n){ __p++; if (f.name === 'frame'){ if (mine.size) __full++; note(mine.size > 0); } } }); if (f.name === 'frame'){ mine.add(id); __loops = Math.max(__loops, mine.size); } return id; };
  window.cancelAnimationFrame = id => { mine.delete(id); ca.call(window, id); };
  window.__hide = h => { Object.defineProperty(document, 'visibilityState', {configurable:true, get:() => h ? 'hidden' : 'visible'}); Object.defineProperty(document, 'hidden', {configurable:true, get:() => h}); document.dispatchEvent(new Event('visibilitychange')); };
  window.__age = ms => { const r = window.__WV.W.rest; if (r) r.age(ms); };
  window.__now = () => { const W = window.__WV.W; return W.rest ? W.rest.now() : {}; };
  if (!localStorage.getItem('windvale.prefs')) localStorage.setItem('windvale.prefs', JSON.stringify({seen:{primer:1}, gfxAuto:true})); })();""" % relay.server_address[1]
bad = []
def ok(n, v, d=''):
    print('ok  ' if v else 'FAIL', n, '' if v else d, flush=True); v or bad.append(n)

class Dev:
    def __init__(self, b, name, w=390, h=844, init=None):
        self.c = b.new_context(viewport={'width': w, 'height': h}, device_scale_factor=2, service_workers='block'); self.c.add_init_script(init or INIT)
        self.g = self.c.new_page(); self.name = name; self.errs = []; self.g.on('pageerror', lambda e: self.errs.append(str(e)[:300]))
        self.g.goto(URL); self.g.wait_for_function('() => window.__WV && window.__WV.W.ready', timeout=20000)
    def ev(self, js, a=None): return self.g.evaluate(js, a)
    def click(self, sel): self.g.locator(sel).first.evaluate('e => e.click()')        # the button only: no pointer, which would wake the picture by itself
    def rate(self, ms=2000):
        a = self.ev('[__p, __r, performance.now()]'); self.g.wait_for_timeout(ms); z = self.ev('[__p, __r, performance.now()]'); s = (z[2] - a[2]) / 1000
        return round((z[0] - a[0]) / s, 1), round((z[1] - a[1]) / s, 1)
    def full(self, ms=600):
        """From rest: is (nearly) every picture of this while, counted from the first one, at full speed? Also how many there were.
        By the pictures' own times: on a busy Mac the wait itself can last longer than the 0.7 seconds at full speed."""
        self.g.wait_for_timeout(ms + 100); L = self.ev('__rec'); L = [x[1] for x in L if x[0] - L[0][0] < ms][1:]; return len(L) > 3 and sum(L) >= .85 * len(L), len(L), sum(L)
    def asleep(self): self.ev('__age(65000)'); self.g.wait_for_timeout(300); r = self.rate(800); self.ev('() => { __rec.length = 0; }'); return r
    def wakes(self, what, do):
        z = self.asleep(); do(); r = self.rate(1000); ok(f'{self.name}: {what} wakes it', z == (0, 0) and r[0] > 8, (z, r))
    def smooth(self, what, do, secs=2.5, least=3, then=True, more='', after=850, pauses=0):
        """From rest: every picture in which something moves is at full speed, looked at after the 0.7 seconds that a touch alone gives, and it ends."""
        z = self.asleep(); t0 = self.ev('() => { __rec.length = 0; return performance.now(); }'); do(); self.g.wait_for_timeout(int(secs * 1000))
        L = [(t - t0, full, by or tw) for t, full, by, tw in self.ev('__rec')]; late = [x for x in L if x[2] and x[0] > after]; full = sum(x[1] for x in late)
        ok(f'{self.name}: {what}: at full speed until it stands still', z == (0, 0) and len(late) >= least and full >= .95 * len(late) - pauses and not L[-1][2] and then, (z, f'{full} of {len(late)} moving pictures after {after} ms', f'moving until {max([x[0] for x in L if x[2]] or [0]):.0f} ms', L[-1:], then, more))
    def calm(self):
        for k in ('close', 'closeover', 'gateok', 'toastok', 'recapok'): self.ev("k => document.querySelectorAll('[data-act=' + k + ']').forEach(b => b.click())", k)
    def move(self, q=.3):
        return self.ev("""q => { const V = window.__WV, n = V.G.moves.length, L = V.canAct() ? V.placementsNow().list : []; if (!L.length) return false; const c = L[Math.floor(q * L.length)];
          V.act({t:'place', x:c.x, y:c.y, r:c.r, f:-1}); return V.G.moves.length > n; }""", q)
    def shown(self):
        """Every tile of the game stands on the island, at rest on the ground, and nothing is still moving or waiting to be built."""
        return self.ev("""() => { const V = window.__WV, n = __now(), up = V.W.scene.children.flatMap(g => g.children).map(g => g.children).find(l => l.length >= V.S.placed.length) || [];
          return !n.tweens && !n.pend && up.length === V.S.placed.length && up.every(o => o.position.y === 0 && o.scale.x === 1); }""")
    def until(self, js, secs=10):
        t0 = time.time()
        while time.time() - t0 < secs:
            if self.ev(js): return True
            time.sleep(.05)
        return False

def game(b):
    d = Dev(b, 'game'); d.g.wait_for_timeout(1500)
    r = d.rate(); ok('home: it turns at first', 15 < r[0] < 42, r); z = d.asleep(); ok('home: rests after a minute', z == (0, 0), z); d.wakes('home page, a mouse move', lambda: d.g.mouse.move(100, 200))
    d.asleep(); d.click('[data-act=local]'); d.g.wait_for_timeout(1500); d.calm(); d.g.wait_for_timeout(2000)
    ok('game: started from a page at rest, its first tile is shown', d.shown(), d.ev('__now()'))
    r0 = d.rate(); ok('game: moving at first', 12 < r0[0] < 42, r0)
    d.ev('__age(25000)'); d.g.wait_for_timeout(300); r1 = d.rate(); ok('game: slower after 20 seconds', 5 < r1[0] < 19 and r1[0] < r0[0], (r0, r1))
    d.ev('__age(65000)'); d.g.wait_for_timeout(300); r2 = d.rate(); ok('game: rests after a minute, and asks for no picture', r2 == (0, 0), r2)
    d.g.wait_for_timeout(1500); at = '() => [__now().clock || 0, performance.now() / 1000]'; c0 = d.ev(at); d.g.mouse.move(200, 300); d.g.wait_for_timeout(60); c1 = d.ev(at)   # no further on than the time since the touch
    ok('game: wind and water go on from where they stood', 0 < c1[0] - c0[0] < c1[1] - c0[1] + .05, (c0, c1))
    r3 = d.rate(); ok('game: a pointer move wakes it', r3[0] > 8, r3)
    d.wakes('a key', lambda: d.g.keyboard.press('Shift')); d.wakes('the wheel', lambda: d.g.mouse.wheel(0, 40)); d.wakes('a touch', lambda: (d.g.mouse.down(), d.g.mouse.up())); d.g.wait_for_timeout(300); d.calm()
    d.wakes('a new size', lambda: d.g.set_viewport_size({'width': 400, 'height': 830}))
    d.asleep(); d.ev('__hide(true)'); d.g.wait_for_timeout(200); z = d.rate(600); d.ev('__hide(false)'); r = d.rate(1000); ok('game: coming back to the page wakes it', z == (0, 0) and r[0] > 8, (z, r))
    # from rest: the view glides all the way, a square is tried, the tile is placed; all of it at full speed and to the end
    z = d.asleep(); d.click('[data-act=vright]'); r = d.full(); d.g.wait_for_timeout(1500); c = d.ev('() => { const c = __WV.W.cam; return Math.abs(c.yaw - c.g.yaw) + Math.abs(c.tx - c.g.tx) + Math.abs(c.dist - c.g.dist); }')
    ok('game: the view turns from rest at full speed, to the end', z == (0, 0) and r[0] and c < .02, (z, r, c))
    z = d.asleep(); d.ev('() => { const V = __WV, c = V.placementsNow().list[0]; V.pickCell(c.x, c.y, null, -1); }'); r = d.full(); d.g.wait_for_timeout(1500)
    h = d.ev('() => { const V = __WV, p = V.ui.pick; let y = null; V.W.scene.traverse(o => { if (o.children.length === 2 && o.parent && Math.abs(o.position.x - p.x) < .002 && Math.abs(o.position.z - p.y) < .002 && o.position.y > .05 && o.position.y < .3) y = o.position.y; }); return y; }')
    ok('game: a tile tried from rest comes down over its square', z == (0, 0) and r[0] and h is not None, (z, r, h))
    d.click('[data-act=pickcancel]'); z = d.asleep(); n = d.ev('__WV.S.placed.length'); d.move(); r = d.full(); d.g.wait_for_timeout(1500)
    ok('game: a tile placed from rest lands', z == (0, 0) and r[0] and d.ev('__WV.S.placed.length') == n + 1 and d.shown(), (z, r, d.ev('__now()')))
    # the pass screen now lies over the island
    ok('game: the pass screen is up', d.g.locator('.gate').count() == 1); r = d.rate(); ok('pass screen: few pictures behind it', 3 < r[0] < 14, r)
    d.ev('__age(11000)'); d.g.wait_for_timeout(300); z = d.rate(800); ok('pass screen: none after 10 seconds', z == (0, 0), z); d.click('[data-act=gateok]'); r = d.rate(1000); ok('pass screen: closing it wakes the island', r[0] > 12, r)
    d.calm(); d.click('[data-act=menu]'); d.g.wait_for_timeout(900); r = d.rate(); ok('menu: few pictures behind it', 3 < r[0] < 14, r); d.ev('__age(11000)'); d.g.wait_for_timeout(300); z = d.rate(800); ok('menu: none after 10 seconds', z == (0, 0), z)
    d.calm(); r = d.rate(1000); ok('menu: closing it wakes the island', r[0] > 12, r)
    # a long game opened from a home page at rest: its tiles are built a few for every picture
    longer(d)
    gid = d.ev("""() => { const V = window.__WV; for (let i = 0; i < 60 && V.S.phase === 'play'; i++){ const L = V.placementsNow().list, c = L[(i * 7) % L.length]; V.act({t:'place', x:c.x, y:c.y, r:c.r, f:-1}); } return V.G.gid; }"""); d.calm(); d.ev('__WV.goHome()'); d.g.wait_for_timeout(2500)
    z = d.asleep(); d.ev('() => { __rec.length = 0; }'); d.ev('g => __WV.openGame(g)', gid); done = d.until('() => !__now().pend', 20); d.calm(); d.g.wait_for_timeout(1500); L = d.ev('__rec.filter(r => r[3])'); full = sum(x[1] for x in L)
    ok('a long game opened from rest is built at full speed, to the last tile', z == (0, 0) and done and L and full >= len(L) - 1 and d.shown() and d.ev('__WV.S.placed.length') > 40, (z, done, f'{full} of {len(L)}', d.ev('__now()'), d.ev('__WV.S.placed.length')))
    ending(d)
    # the graphics are taken away and given back while the picture rests: the page starts itself again and draws
    z = d.asleep(); d.ev("() => { window.__before = 1; const x = __WV.W.renderer.getContext().getExtension('WEBGL_lose_context'); x.loseContext(); setTimeout(() => x.restoreContext(), 500); }")
    try: d.g.wait_for_function('() => !window.__before && window.__WV && __WV.W.ready && __WV.S && !__now().pend', timeout=20000); back = True
    except Exception: back = False
    d.calm(); r = d.rate(1000); ok('graphics lost and restored at rest: the game is drawn again', z == (0, 0) and back and r[0] > 8, (z, back, r))
    d.ev('__WV.W.setQuality("low")'); d.g.wait_for_timeout(2000); z = d.asleep(); ok('Simple graphics: rests too', z == (0, 0), z)
    ok('game: never more than one loop', d.ev('__loops') == 1, d.ev('__loops')); ok('game: no page errors', not d.errs, d.errs[:2]); d.c.close()

def longer(d):
    """Movements that last longer than the 0.7 seconds a touch keeps the picture going."""
    d.ev('() => { const p = __WV.prefs; p.gate = p.recap = p.coach = false; }'); d.calm(); m = d.g.mouse
    for i in range(14): d.move(.1 + .06 * i); d.calm()
    d.g.wait_for_timeout(2500); d.ev('() => { const W = __WV.W, c = W.cam; c.g.dist = 1.7; c.g.tx = c.bounds.x0; c.g.tz = c.bounds.z0; W.poke(); }'); d.g.wait_for_timeout(2500)
    d.smooth('the view goes from one corner to the whole island', lambda: d.click('[data-act=vfit]'))
    def drag(secs, pause=0):
        m.move(120, 420); m.down(); t0 = time.time(); k = 0
        while time.time() - t0 < secs: k += 1; m.move(120 + (k * 3) % 150, 420 - (k * 2) % 90); time.sleep(.012)
        if pause: time.sleep(pause)
    d.smooth('a finger drags the island for two seconds', lambda: (drag(2.2), m.up()), least=10)
    def slow(): drag(.3, 1.6); m.move(240, 430); m.move(140, 380); drag(.9); m.up()
    d.smooth('a finger drags, holds still and drags on', slow, least=8, pauses=1)   # the first picture after the pause follows no other; d.calm()
    # the tile in hand goes to a square far away
    far = """() => { const V = __WV, L = V.placementsNow().list; let b = [0]; for (const p of L) for (const q of L){ const e = Math.hypot(p.x - q.x, p.y - q.y); if (e > b[0]) b = [e, p, q]; } return b; }"""
    e, p, q = d.ev(far); pick = 'c => __WV.pickCell(c.x, c.y, null, -1)'; d.ev(pick, p); d.g.wait_for_timeout(2500)
    d.ev('p => { __WV.W.scene.traverse(o => { if (o.children.length === 2 && o.parent && Math.abs(o.position.x - p.x) < .01 && Math.abs(o.position.z - p.y) < .01 && o.position.y > .05 && o.position.y < .3) window.__watch = o; }); }', p)
    d.smooth(f'the tile in hand goes to a square {e:.0f} squares away', lambda: d.ev(pick, q), after=50, more=d.ev('!!window.__watch'))
    at = d.ev('() => { const h = window.__watch; return h ? [h.position.x, h.position.z] : null; }'); ok('game: the tile in hand is over that square', at and abs(at[0] - q['x']) < .01 and abs(at[1] - q['y']) < .01, (at, q)); d.ev('() => { window.__watch = null; }'); d.click('[data-act=pickcancel]')
    # a move that pays: sparkles, a number that rises, the wanderer on its way home. Until there is one, every move sends a figure out if it can
    for i in range(70):
        if (found := d.ev(FIND, 'pays')): break
        d.ev(ANY, i); d.calm()
    d.g.wait_for_timeout(3500); d.calm(); d.smooth('a move that pays', lambda: d.ev('a => __WV.act(a)', found), secs=4.5, least=12, then=bool(found))

# the first move that pays points at once, or the one that ends the game; any other move
FIND = """what => { const V = window.__WV, E = V.E, sum = S => Object.values(S.score).reduce((a, b) => a + b, 0), now = sum(V.S);
  for (const c of V.placementsNow().list) for (const f of [-1, ...E.meepleOptions(V.S, c.x, c.y, c.r)]){ const a = {t:'place', x:c.x, y:c.y, r:c.r, f}; let N = null; try { N = E.apply(V.S, a); } catch (_) {}
    if (N && (what === 'ends' ? N.phase === 'over' : N.phase === 'play' && sum(N) > now)) return a; } return null; }"""
ANY = """i => { const V = window.__WV, L = V.placementsNow().list, c = L[(i * 7) % L.length], o = V.E.meepleOptions(V.S, c.x, c.y, c.r); V.act({t:'place', x:c.x, y:c.y, r:c.r, f:o.length ? o[0] : -1}); }"""

def ending(d):
    """The last move of the game with all its effects, and the final scores over the island."""
    for i in range(130):
        if (last := d.ev(FIND, 'ends')) or d.ev("__WV.S.phase !== 'play'"): break
        d.ev(ANY, i)
    d.calm(); d.g.wait_for_timeout(4000); d.smooth('the last move of the game', lambda: d.ev('a => __WV.act(a)', last), secs=11, least=10, then=bool(last))
    ok('final scores: they are up', d.ev("__WV.S.phase === 'over'") and d.g.locator('.scrim').count() == 1); d.ev('__age(11000)'); d.g.wait_for_timeout(300); z = d.rate(3000); ok('final scores: no pictures after 10 seconds', z == (0, 0), z)

def left(b):
    """Devices really left alone for over a minute where the game itself keeps trying something: waiting for the other player, without a connection, new to the game."""
    r2 = serve_relay(0); held = []; get = r2.get_request; r2.get_request = lambda: (lambda c: (held.append(c[0]), c)[1])(get())
    mine = INIT.replace(':%d' % relay.server_address[1], ':%d' % r2.server_address[1])
    w = Dev(b, 'lobby'); w.g.fill('#myname', 'Ana'); w.click('[data-act=hostnet]')
    c = Dev(b, 'cut off', init=mine); c.g.fill('#myname', 'Ana'); c.click('[data-act=hostnet]'); c.calm(); code = c.ev('__WV.G.gid')
    o = Dev(b, 'cut off too', init=mine); o.g.fill('#myname', 'Ben'); o.click('[data-act=joinnet]'); o.g.fill('#jcode', code); o.click('[data-act=joingo]'); o.g.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=20000)
    n = Dev(b, 'new device', init=INIT[:INIT.index("  if (!localStorage.getItem('windvale.prefs'))")] + '})();')
    for d in (c, o): d.calm()
    c.g.wait_for_timeout(3000); on = [d.ev('__WV.NET.status') for d in (c, o)]; r2.shutdown(); r2.server_close()
    for k in held:
        try: k.shutdown(socket.SHUT_RDWR)
        except OSError: pass
    c.g.wait_for_timeout(80000); off = [d.ev('__WV.NET.status') for d in (c, o)]; ok('cut off: both had a connection and lost it', on == ['online'] * 2 and 'online' not in off, (on, off))
    for d in (w, c, o, n):
        r = d.rate(4000); css = d.ev("document.getAnimations().filter(a => a.playState === 'running').length"); ok(f'{d.name}: rests by itself when really left alone', r == (0, 0) and not css, (r, css))
    q = n.ev('[__WV.prefs.gfxAuto, __WV.W.quality]'); ok('new device: its check of the graphics came to an end and left them Lush', q == [True, 'high'], q)
    for d in (w, c, o, n): ok(f'{d.name}: no page errors', not d.errs, d.errs[:2]); d.c.close()

def online(b, real):
    a = Dev(b, 'phone'); a.g.fill('#myname', 'Ana'); a.click('[data-act=hostnet]'); a.calm(); code = a.ev('__WV.G.gid')
    t = Dev(b, 'table', 1180, 820); t.click('[data-act=astable]'); t.g.fill('#jcode', code); t.click('[data-act=joingo]'); t.g.wait_for_function('() => window.__WV.G && window.__WV.G.hostSeat', timeout=20000)
    o = Dev(b, 'guest'); o.g.fill('#myname', 'Ben'); o.click('[data-act=joinnet]'); o.g.fill('#jcode', code); o.click('[data-act=joingo]'); o.g.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=20000)
    for d in (a, t, o): d.calm()
    a.g.wait_for_timeout(7000)                  # a game just opened takes in what came before quietly
    for k, (who, rest) in enumerate(((a, (t, o)), (o, (t, a)))):
        z = [d.asleep() for d in rest]; [d.ev('() => { __rec.length = 0; }') for d in rest]; n = who.ev('__WV.S.placed.length'); went = who.move()
        for d, y in zip(rest, z):
            came = d.until(f'() => __WV.S.placed.length === {n + 1}'); d.g.wait_for_timeout(1500); L = [x for x in d.ev('__rec.filter(r => r[3])')]; full = sum(x[1] for x in L)
            ok(f'{d.name}: a move from the {who.name} wakes it, moves at full speed and lands', y == (0, 0) and went and came and len(L) > 9 and full >= .95 * len(L) and d.shown(), (y, went, came, f'{full} of {len(L)}', d.ev('__now()')))
    z = t.asleep(); o.calm(); o.ev("__WV.act({t:'undo'})"); came = t.until(f'() => __WV.S.placed.length === {n}'); t.g.wait_for_timeout(1500); ok('table: a move taken back from rest is taken off the island', z == (0, 0) and came and t.shown(), (z, came, t.ev('__now()')))
    if real:
        for d in (a, t, o): d.calm(); d.ev('__WV.W.poke()')
        r0 = [d.rate(1000) for d in (a, t, o)]; a.g.wait_for_timeout(72000)
        for d, q in zip((a, t, o), r0):
            r = d.rate(4000); css = d.ev("document.getAnimations().filter(a => a.playState === 'running').length"); ok(f'{d.name}: rests by itself when really left alone: no pictures, no animations', q[0] > 12 and r == (0, 0) and not css, (q, r, css))
        n = a.ev('__WV.S.placed.length'); who = a if a.ev('__WV.canAct()') else o; who.move(); came = t.until(f'() => __WV.S.placed.length === {n + 1}'); t.g.wait_for_timeout(2000); ok('table: and the next move is shown', came and t.shown(), t.ev('__now()'))
    for d in (a, t, o): ok(f'{d.name}: never more than one loop', d.ev('__loops') == 1, d.ev('__loops')); ok(f'{d.name}: no page errors', not d.errs, d.errs[:2]); d.c.close()

with sync_playwright() as p:
    b = p.chromium.launch(channel='chrome', headless=True, args=['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'])
    quick = 'quick' in sys.argv
    for f in [lambda: game(b), lambda: online(b, not quick)] + ([] if quick else [lambda: left(b)]):
        try: f()
        except Exception as e: ok('ran to the end', False, str(e)[:400])
    b.close()
print('all passed' if not bad else f'{len(bad)} failed'); sys.exit(bool(bad))
