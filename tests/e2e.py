#!/usr/bin/env python3
"""End-to-end tests with Playwright (Python) driving the installed Google Chrome at phone size.
Separate browser contexts are separate phones. tests/mock_relay.py stands in for the game relay (POST + WebSocket) and
for ntfy.sh (JSON turn alerts). LIVE=https://jeremyeic.github.io/windvale/ plays the published site through the real relay.
Moves go through the real interface: a tile spot is picked (one test taps the 3D island itself), turned with the
rotate button, then confirmed with the Place / wanderer buttons.
Run (build first): <venv>/bin/python tests/e2e.py [--only name,name] [--shots DIR]
"""
import json, os, random, re, struct, sys, tempfile, threading, time, shutil, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler, SimpleHTTPRequestHandler
from functools import partial
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.environ.get('WV_SHOTS') or None   # a folder to save screenshots in
if '--shots' in sys.argv: SHOTS = sys.argv[sys.argv.index('--shots') + 1]; os.makedirs(SHOTS, exist_ok=True)
ONLY = sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else None
WEBKIT = '--webkit' in sys.argv      # Safari's engine (what every iPhone browser uses); sound and offline tests need Chrome
PHONE = {'width': 390, 'height': 844}
GPU = ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
NOISE = re.compile(r'GPU stall|WebGL|Automatic fallback|ReadPixels|GroupMarkerNotSet')
results = []

# ---------------- mock game relay (moves) + ntfy alerts: tests/mock_relay.py ----------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_relay import RELAY, serve_relay

def serve(handler, port):
    s = ThreadingHTTPServer(('127.0.0.1', port), handler); s.daemon_threads = True
    s.handle_error = lambda *a: None          # closed phones drop their connections; that's expected
    threading.Thread(target=s.serve_forever, daemon=True).start(); return s
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
# free ports picked by the system (fixed ones clash with other local servers); WV_PORT pins the site's (relay: +1)
_pin = int(os.environ.get("WV_PORT") or 0)
_site = serve(partial(Quiet, directory=ROOT), _pin); _relay = serve_relay(_pin + 1 if _pin else 0)
SITE_PORT, RELAY_PORT = _site.server_address[1], _relay.server_address[1]
# LIVE=https://jeremyeic.github.io/windvale/ plays the published site through the real game relay (alerts stay mocked)
LIVE = os.environ.get('LIVE')
URL = LIVE or 'http://127.0.0.1:%d/' % SITE_PORT
INIT = """(() => { const R='http://127.0.0.1:%d'; window.__RELAY=R;
  const of=window.fetch; window.fetch=(u,o)=>of(typeof u==='string'?u.replace('https://ntfy.sh',R):u,o);
  window.__hide=h=>{ Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>h?'hidden':'visible'}); Object.defineProperty(document,'hidden',{configurable:true,get:()=>!!h}); document.dispatchEvent(new Event('visibilitychange')); };
  window.__flashes=0; const watch=()=>new MutationObserver(ms=>{ for(const m of ms) for(const n of m.addedNodes) if(n.classList&&n.classList.contains('turnflash')) window.__flashes++; }).observe(document.documentElement,{childList:true,subtree:true});
  if(document.documentElement) watch(); else document.addEventListener('readystatechange', watch, {once:true});
})();""" % RELAY_PORT
if LIVE: INIT = INIT.replace(" window.__RELAY=R;", "").replace("window.fetch=(u,o)=>of(typeof u==='string'?u.replace('https://ntfy.sh',R):u,o);", "")
def _fake_ntfy(route, request):
    """LIVE: turn alerts (to the relay's /alert) are caught here instead of reaching ntfy.sh (an https page can't reach the local mock)."""
    if request.method == 'POST':
        try: RELAY.alerts.append(json.loads(request.post_data or '{}'))
        except ValueError: pass
    route.fulfill(status=200, body='{}', headers={'Access-Control-Allow-Origin': '*', 'Content-Type': 'application/json'})

# ---------------- helpers ----------------
class Phone:
    def __init__(self, ctx, name):
        self.ctx = ctx; self.name = name; self.errors = []
        self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        self.page.on('console', lambda m: m.type == 'error' and not NOISE.search(m.text) and self.errors.append(m.text))
        self.page.on('pageerror', lambda e: self.errors.append('pageerror: ' + str(e)))
    def ev(self, js, arg=None): return self.page.evaluate(js, arg) if arg is not None else self.page.evaluate(js)
    def click(self, sel, timeout=6000): self.page.locator(sel).first.click(timeout=timeout)
    def visible(self, sel):
        loc = self.page.locator(sel); return loc.count() > 0 and loc.first.is_visible()
    def moves(self): return self.ev('() => window.__WV.G ? window.__WV.G.moves.length : -1')
    def hash(self): return self.ev('() => window.__WV.S ? window.__WV.P.stateHash(window.__WV.S) : null')
    def shot(self, n):
        if SHOTS: self.page.screenshot(path=os.path.join(SHOTS, n + '.png'))

def new_ctx(browser, seen=True, **kw):
    if WEBKIT: ctx = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, service_workers='block', **kw)
    else: ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, service_workers='block', permissions=['microphone', 'clipboard-read', 'clipboard-write'], **kw)
    ctx.add_init_script(INIT)
    if LIVE: ctx.route('https://ntfy.sh/**', _fake_ntfy); ctx.route('https://game-relay.jeremyeichhorn.workers.dev/alert', _fake_ntfy)
    if seen: ctx.add_init_script("try{ if(!localStorage.getItem('windvale.prefs')) localStorage.setItem('windvale.prefs', JSON.stringify({seen:{primer:1}})); }catch(e){}")
    return ctx

def dismiss(ph):
    for _ in range(6):
        did = False
        for sel in ['.gate [data-act=gateok]', '.toast [data-act=toastok]', '[data-act=recapok]']:
            loc = ph.page.locator(sel)
            if loc.count() and loc.first.is_visible():
                try: loc.first.click(timeout=1500); did = True
                except Exception: pass
        if not did: return
def bar(ph):
    """Close the pass screen, toasts, any open sheet and the final scores so the board and dock are reachable."""
    for _ in range(4):
        dismiss(ph)
        if not ph.page.locator('#layer .scrim').count(): return
        for sel in ('.scrim [data-act=close]', '.scrim [data-act=closeover]'):
            if ph.page.locator(sel).count():
                try: ph.page.locator(sel).first.click(timeout=2000); break
                except Exception: pass
        time.sleep(0.2)

def choose(ph, rng):
    r = [rng.random() for _ in range(3)]
    return ph.ev("""([r1,r2,r3]) => { const V=window.__WV; if (!V.S || V.S.phase!=='play' || !V.canAct()) return null;
      const L=V.placementsNow().list; if (!L.length) return null; const c=L[Math.floor(r1*L.length)];
      const o=V.E.meepleOptions(V.S,c.x,c.y,c.r); const f=(o.length && r2<0.5)?o[Math.floor(r3*o.length)]:-1;
      return {x:c.x, y:c.y, r:c.r, f}; }""", r)

def ui_do(ph, a):
    """One placement through the interface: pick the spot, turn the tile with the rotate button, Place, choose the wanderer, confirm."""
    bar(ph)
    if not ph.ev('(a) => window.__WV.pickCell(a.x, a.y, null, -1)', a): raise Exception('spot not offered %s' % a)
    for _ in range(4):
        if ph.ev('() => window.__WV.ui.pick.r') == a['r']: break
        ph.click('[data-act=rotR]')
    if ph.ev('() => window.__WV.ui.pick.r') != a['r']: raise Exception('could not turn to %s' % a)
    ph.click('[data-act=placego]')
    if ph.ev('() => !!(window.__WV.ui.pick && window.__WV.ui.pick.stage === "wanderer")'):
        ph.click('[data-act=optpick][data-f="%d"]' % a['f'])
        ph.click('[data-act=commit]')

def play_one(ph, rng):
    a = choose(ph, rng)
    if a is None: return None
    m0 = ph.moves(); ui_do(ph, a)
    return wait_moves(ph, m0 + 1, 6)

def wait_moves(ph, n, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if ph.moves() >= n: return True
        time.sleep(0.05)
    return False

def check(name, cond, detail=''):
    results.append((name, bool(cond), detail)); print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(detail)) if detail and not cond else ''), flush=True)
    return cond

def no_errors(name, *phones):
    errs = [p.name + ': ' + e for p in phones for e in p.errors]
    check(name + ': no console errors', not errs, errs[:5])

def host_online(ph, name):
    ph.page.goto(URL); ph.page.fill('#myname', name)
    ph.click('[data-act=hostnet]'); bar(ph)
    return ph.ev('() => window.__WV.G.gid')
def join_code(ph, name, code, seat=True):
    ph.page.goto(URL); ph.page.fill('#myname', name); ph.click('[data-act=joinnet]'); ph.page.fill('#jcode', code); ph.click('[data-act=joingo]')
    if seat: ph.page.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=20000)

def actor_phone(A, B):
    seat = A.ev('() => { const V=window.__WV, G=V.G; return G.oneSeat ? G.oneSeat : V.E.actor(V.S); }')
    return (A, B) if A.ev('() => window.__WV.G.mySeat') == seat else (B, A)

def play_two(A, B, rng, steps, undo_at=(), label='online'):
    """Play moves on whichever phone holds the acting seat, checking both phones stay in step."""
    mism = 0
    for i in range(steps):
        if A.ev('() => window.__WV.S.phase') == 'over': break
        if i in undo_at:
            # the phone that made the last move takes it back
            last = A.ev('() => window.__WV.S.by')
            me = A if A.ev('() => window.__WV.G.mySeat') == last else B
            other = B if me is A else A
            if me.ev('() => window.__WV.canUndo()'):
                n0 = me.moves(); bar(me)
                me.click('[data-act=undo]'); me.click('[data-act=undook]')
                wait_moves(other, n0 + 1); time.sleep(0.3)
                if not check(label + ': take-back syncs at move %d' % n0, A.hash() == B.hash() and A.ev('() => window.__WV.S.placed.length') == B.ev('() => window.__WV.S.placed.length'), (A.hash(), B.hash())): mism += 1
                continue
        me, other = actor_phone(A, B)
        a = choose(me, rng)
        if a is None: time.sleep(0.2); continue
        n0 = me.moves()
        try: ui_do(me, a)
        except Exception as e:
            me.shot('fail-%s-%d' % (label, i)); check(label + ': UI move %s' % json.dumps(a), False, str(e)[:300]); return False
        if not wait_moves(me, n0 + 1, 6): check(label + ': move registered %s' % json.dumps(a), False); return False
        if not wait_moves(other, n0 + 1, 15): other.shot('fail-recv-%s-%d' % (label, i)); check(label + ': other phone got move %d' % (n0 + 1), False); return False
        if A.hash() != B.hash():
            time.sleep(0.6)
            if A.hash() != B.hash(): mism += 1; check(label + ': hashes match after move %d' % n0, False, (A.hash(), B.hash()))
    return mism == 0

def island_tap(ph):
    """Tap a highlighted spot on the 3D island itself and confirm the interface picked that spot."""
    time.sleep(1.2)
    spot = ph.ev("""() => { const V=window.__WV; const H=innerHeight; const out=[];
      for (const c of V.placementsNow().cells.values()){ const p=V.W.screenOf(c.x, c.y); if (p.front && p.x>40 && p.x<innerWidth-40 && p.y>200 && p.y<H-330) out.push({x:c.x, y:c.y, sx:p.x, sy:p.y}); }
      const el = out.length ? document.elementFromPoint(out[0].sx, out[0].sy) : null;
      return out.length ? Object.assign(out[0], {top: el && (el.id || el.tagName)}) : null; }""")
    if not spot: return check('island tap: a spot is on screen', False)
    ph.page.mouse.click(spot['sx'], spot['sy'])
    time.sleep(0.4)
    got = ph.ev('() => window.__WV.ui.pick && [window.__WV.ui.pick.x, window.__WV.ui.pick.y]')
    return check('island tap: tapping the 3D island picks that spot', got == [spot['x'], spot['y']], (spot, got))

# ---------------- tests ----------------
def t_onephone(browser):
    ctx = new_ctx(browser, seen=False); ph = Phone(ctx, 'solo'); rng = random.Random(7)
    ph.page.goto(URL)
    ph.page.wait_for_function('() => window.__WV && window.__WV.W.ready', timeout=15000)
    check('home loads with the 3D island', ph.visible('[data-act=local]') and ph.ev('() => window.__WV.W.ready'))
    ph.shot('home'); ph.page.fill('#myname', 'Ana'); ph.click('[data-act=local]')
    check('one phone: first game shows the how-to slides', ph.visible('.scrim [data-act=close]'))
    bar(ph); ph.shot('solo-start')
    island_tap(ph)
    ph.ev('() => { window.__WV.ui.pick = null; window.__WV.render(); }')
    n = 0; undone = False
    while ph.ev('() => window.__WV.S.phase') != 'over' and n < 320:
        if n == 9 and not undone:
            m0 = ph.moves(); p0 = ph.ev('() => window.__WV.S.placed.length'); bar(ph)
            ph.click('[data-act=undo]'); ph.click('[data-act=undook]'); wait_moves(ph, m0 + 1, 4)
            check('one phone: take-back removes the last tile', ph.ev('() => window.__WV.S.placed.length') == p0 - 1, (p0, ph.ev('() => window.__WV.S.placed.length')))
            undone = True; n += 1; continue
        a = choose(ph, rng)
        if a is None: dismiss(ph); time.sleep(0.2); n += 1; continue
        m0 = ph.moves()
        try: ui_do(ph, a)
        except Exception as e: ph.shot('fail-solo'); check('one phone: UI move ' + json.dumps(a), False, str(e)[:300]); break
        if not wait_moves(ph, m0 + 1, 5): ph.shot('fail-solo-reg'); check('one phone: move registered ' + json.dumps(a), False); break
        if n == 1:
            time.sleep(0.3); check('one phone: pass-the-phone screen between turns', ph.visible('.gate [data-act=gateok]')); ph.shot('solo-gate')
        if n in (12, 40): bar(ph); ph.shot('solo-mid-%d' % n)
        if n == 14: wander_check(ph)
        n += 1
    over = ph.ev('() => window.__WV.S.phase') == 'over'
    check('one phone: game finishes (%d turns)' % n, over)
    if over:
        ph.page.wait_for_selector('.scrim [data-act=closeover]', timeout=15000); time.sleep(1.2); ph.shot('solo-over')
        S = ph.ev('() => { const S=window.__WV.S; return {placed:S.placed.length, disc:S.disc.length, score:S.score, winner:S.winner, left:S.left, x:S.x || 0, total:window.__WV.E.total(S.x || 0)}; }')
        check('one phone: every tile placed or set aside', S['placed'] + S['disc'] == S['total'] and S['total'] == (116 if S['x'] == 15 else 72), S)
        txt = ph.page.locator('#layer').inner_text()
        check('one phone: final scores show both totals', str(S['score']['A']) in txt and str(S['score']['B']) in txt, txt[:300])
        ph.click('[data-act=rematch]'); time.sleep(0.5); bar(ph)
        check('one phone: rematch starts a fresh game', ph.ev('() => window.__WV.S.phase === "play" && window.__WV.G.moves.length === 0'))
    no_errors('one phone', ph); ctx.close()

def wander_check(ph):
    """Tapping a player's wanderer pips flies the camera to their wanderers; a row in the player sheet does too."""
    bar(ph)
    seat = ph.ev('() => ["A","B"].find(s => window.__WV.W.wanderers(s).length)')
    if not seat: return
    L = ph.ev('(s) => window.__WV.W.wanderers(s)', seat)
    ph.click('.pchip.%s [data-act=wfocus]' % seat); time.sleep(0.3)
    g = ph.ev('() => window.__WV.W.cam.g')
    check('one phone: tapping wanderer pips flies to the first wanderer', abs(g['tx'] - L[0]['x']) < 0.06 and abs(g['tz'] - L[0]['z']) < 0.3, (g, L[0]))
    if len(L) > 1:
        bar(ph); ph.click('.pchip.%s [data-act=wfocus]' % seat); time.sleep(0.3); g = ph.ev('() => window.__WV.W.cam.g')
        check('one phone: tapping again goes to the next one', abs(g['tx'] - L[1]['x']) < 0.06, (g, L[1]))
    bar(ph); ph.click('.pchip.%s .av' % seat); time.sleep(0.3)
    rows = ph.page.locator('.scrim [data-act=wshow]')
    check('one phone: player sheet lists wanderers to tap', rows.count() >= 1, rows.count())
    if rows.count():
        i = int(rows.first.get_attribute('data-i')); rows.first.click(); time.sleep(0.3)
        g = ph.ev('() => window.__WV.W.cam.g'); w = [q for q in L if q['i'] == i]
        check('one phone: tapping a sheet row flies to that wanderer', w and abs(g['tx'] - w[0]['x']) < 0.06 and not ph.page.locator('#layer .scrim').count(), (g, w))
    bar(ph); ph.ev('() => { window.__WV.W.fit(); }')

def t_online(browser):
    RELAY.alerts.clear()
    A = Phone(new_ctx(browser), 'A'); B = Phone(new_ctx(browser), 'B'); rng = random.Random(11)
    code = host_online(A, 'Ana'); A.shot('online-host')
    join_code(B, 'Ben', code)
    check('online: guest takes seat B', B.ev('() => window.__WV.G.mySeat') == 'B')
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    check('online: host sees guest name', A.ev('() => window.__WV.G.names.B') == 'Ben')
    check('online: guest sees host name', B.ev('() => window.__WV.G.names.A') == 'Ana')
    ok = play_two(A, B, rng, 24, undo_at=(5, 13, 20))
    check('online: 24 turns in step, with take-backs', ok)
    check('online: turn flash fired on the receiving phone', A.ev('() => window.__flashes') + B.ev('() => window.__flashes') > 0)
    bar(A); bar(B); A.shot('online-A'); B.shot('online-B')
    A.click('[data-act=link]'); B.click('[data-act=link]')
    ha = A.page.locator('#shash').inner_text(); hb = B.page.locator('#shash').inner_text()
    check('online: game check codes match', ha == hb and len(ha) == 4, (ha, hb))
    time.sleep(0.8); A.shot('online-link'); bar(A); bar(B)
    # switch to one phone on A; B watches
    A.click('[data-act=menu]'); A.click('[data-act=onephone]')
    B.page.wait_for_function('() => window.__WV.G.oneSeat === "A"', timeout=10000)
    check('online: other phone switches to watching', not B.ev('() => window.__WV.canAct()'))
    B.shot('watching')
    n0 = A.moves()
    for _ in range(6):
        if A.ev('() => window.__WV.S.phase') != 'play': break
        play_one(A, rng)
    wait_moves(B, A.moves(), 15); time.sleep(0.4)
    check('online: watcher follows one-phone moves', A.hash() == B.hash() and A.moves() >= n0 + 6, (A.moves(), B.moves()))
    bar(A); A.click('[data-act=menu]'); A.click('[data-act=twophones]')
    B.page.wait_for_function('() => !window.__WV.G.oneSeat', timeout=10000)
    check('online: back to two phones', True)
    ok = play_two(A, B, rng, 200)
    check('online: plays to the end in step', ok and A.ev('() => window.__WV.S.phase') == 'over', A.ev('() => window.__WV.S.phase'))
    time.sleep(4); A.shot('online-over-A'); B.shot('online-over-B')
    check('online: both phones agree on the final score', A.ev('() => JSON.stringify([window.__WV.S.score, window.__WV.S.winner])') == B.ev('() => JSON.stringify([window.__WV.S.score, window.__WV.S.winner])'))
    check('online: final scores shown on both phones', A.visible('.scrim [data-act=closeover]') and B.visible('.scrim [data-act=closeover]'))
    # rematch: guest gets an invite and joins it
    A.click('[data-act=rematch]'); time.sleep(0.5)
    try:
        B.page.wait_for_selector('[data-act=invjoin]', timeout=10000); B.click('[data-act=invjoin]')
        B.page.wait_for_function('(g) => window.__WV.G.gid === g', arg=A.ev('() => window.__WV.G.gid'), timeout=10000); okr = True
    except Exception: okr = False
    check('online: rematch invite reaches the other phone and joins', okr and B.ev('() => window.__WV.G.mySeat') == 'A' and A.ev('() => window.__WV.G.mySeat') == 'B')
    if okr:
        ok = play_two(A, B, rng, 4, label='rematch')
        check('online: rematch plays in step', ok)
    no_errors('online', A, B); A.ctx.close(); B.ctx.close()

def t_resume(browser):
    A = Phone(new_ctx(browser), 'A4'); B = Phone(new_ctx(browser), 'B4'); rng = random.Random(4)
    code = host_online(A, 'Ana'); join_code(B, 'Ben', code)
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    play_two(A, B, rng, 9, label='resume')
    B.ctx.close()
    C = Phone(new_ctx(browser), 'C4')
    join_code(C, 'Ben', code, seat=False)
    try: C.page.wait_for_selector('[data-act=resumeas][data-s=B]', timeout=20000); ok = True
    except Exception: ok = False
    check('resume: a new device asks which player you are', ok, C.ev('() => JSON.stringify(window.__WV.G && window.__WV.G.probe)'))
    if not ok: A.ctx.close(); C.ctx.close(); return
    time.sleep(0.8); C.shot('resume-ask')
    names = C.page.locator('[data-act=resumeas]').all_inner_texts()
    check('resume: seat buttons show both names', 'Ana' in names[0] and 'Ben' in names[1], names)
    C.click('[data-act=resumeas][data-s=B]'); time.sleep(0.6)
    check('resume: game rebuilt from the code', C.hash() == A.hash() and C.moves() == A.moves() and C.ev('() => window.__WV.G.mySeat') == 'B', (C.moves(), A.moves()))
    ok = play_two(A, C, rng, 6, label='resume')
    check('resume: resumed device keeps playing in step', ok)
    # local game moved to another device
    D = Phone(new_ctx(browser), 'D4'); D.page.goto(URL); D.page.fill('#myname', 'Ana'); D.click('[data-act=local]'); bar(D)
    for _ in range(7): play_one(D, rng)
    bar(D); D.click('[data-act=menu]'); D.click('[data-act=share]')
    lcode = D.ev('() => window.__WV.G.gid'); D.shot('share-sheet')
    check('resume: share sheet shows the code', lcode in D.page.locator('#layer').inner_text())
    Ephone = Phone(new_ctx(browser), 'E4'); join_code(Ephone, 'Ana', lcode, seat=False)
    try: Ephone.page.wait_for_function('() => window.__WV.G && window.__WV.G.role === "local"', timeout=20000); ok = True
    except Exception: ok = False
    check('resume: pass-and-play game continues on another device', ok and Ephone.hash() == D.hash() and Ephone.moves() == D.moves(), (Ephone.moves(), D.moves()))
    if ok:
        r = play_one(Ephone, rng); check('resume: and can be played there', r)
    no_errors('resume', A, C, D, Ephone)
    for p in (A, C, D, Ephone): p.ctx.close()

def t_upgrade(browser):
    A = Phone(new_ctx(browser), 'A2'); B = Phone(new_ctx(browser), 'B2'); rng = random.Random(5)
    A.page.goto(URL); A.page.fill('#myname', 'Ana'); A.click('[data-act=local]'); bar(A)
    for _ in range(8): play_one(A, rng)
    bar(A); A.click('[data-act=menu]'); A.click('[data-act=upgrade]'); A.click('[data-act=upseat][data-s="A"]'); A.click('[data-act=upgo]')
    code = A.ev('() => window.__WV.G.gid')
    join_code(B, 'Ben', code, seat=False)
    try: B.page.wait_for_selector('[data-act=joinnew]', timeout=20000); okj = True
    except Exception: okj = False
    labels = B.page.locator('[data-act=resumeas],[data-act=joinnew]').all_inner_texts()
    check('upgrade: the second phone asks, offering the open seat under its own name', okj and any('Join as Ben' in l for l in labels) and any('Ana' in l for l in labels), labels)
    if okj: B.click('[data-act=joinnew]')
    B.page.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=15000)
    A.page.wait_for_function('() => window.__WV.G.joined && window.__WV.G.names.B === "Ben"', timeout=15000)
    ok = wait_moves(B, A.moves(), 15); time.sleep(0.3)
    check('upgrade: second phone catches up on every move', ok and A.hash() == B.hash(), (A.moves(), B.moves()))
    check('upgrade: guest got the other seat', B.ev('() => window.__WV.G.mySeat') == 'B')
    ok = play_two(A, B, rng, 12, label='upgrade')
    check('upgrade: keeps playing in step', ok)
    no_errors('upgrade', A, B); A.ctx.close(); B.ctx.close()

def t_alerts(browser):
    RELAY.alerts.clear()
    A = Phone(new_ctx(browser), 'A3'); B = Phone(new_ctx(browser), 'B3'); rng = random.Random(3)
    code = host_online(A, 'Ana'); join_code(B, 'Ben', code)
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    bar(B); B.click('[data-act=link]'); B.click('[data-act=talert]')
    check('alerts: topic shown with copy and test buttons', B.visible('[data-act=acopy]') and B.visible('[data-act=atest]'))
    B.shot('alerts-on'); bar(B)
    A.page.wait_for_function('() => window.__WV.G.alertIds && window.__WV.G.alertIds.B', timeout=10000)
    check('alerts: host learned the guest alert topic', True)
    while A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'B':
        play_one(B, rng); wait_moves(A, B.moves(), 10)
    # B has the game open in front of it: no push when the turn passes to B
    A.page.wait_for_function('() => window.__WV.NET.here("B")', timeout=20000)
    RELAY.alerts.clear()
    while A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'A':
        play_one(A, rng); wait_moves(B, A.moves(), 10)
    time.sleep(1.5)
    check('alerts: no push while the other phone is looking at the game', not RELAY.alerts, RELAY.alerts)
    # B plays back to A, then puts the phone away (page hidden)
    while A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'B':
        play_one(B, rng); wait_moves(A, B.moves(), 10)
    B.ev('() => window.__hide(true)')
    A.page.wait_for_function('() => !window.__WV.NET.here("B")', timeout=10000)
    check('alerts: a hidden phone counts as away', True)
    RELAY.alerts.clear()
    while A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'A':
        play_one(A, rng)
    t0 = time.time()
    while not RELAY.alerts and time.time() - t0 < 10: time.sleep(0.1)
    check('alerts: a push was sent when the turn passed', bool(RELAY.alerts))
    if not RELAY.alerts: return
    al = RELAY.alerts[-1]; click = al['click']
    check('alerts: push goes to the guest topic with a game link', al['topic'].startswith('windvale-turn-') and ('g=' + code) in click and 's=B' in click and 'h=A' in click, al)
    check('alerts: message carries the game check code', 'check ' in al['message'], al['message'])
    wait_moves(B, A.moves(), 10)
    C = Phone(new_ctx(browser), 'C3'); C.page.goto(click)
    ok = wait_moves(C, A.moves(), 15); time.sleep(0.4)
    check('alerts: fresh browser rebuilds the game from the link', ok and C.hash() == A.hash() and C.ev('() => window.__WV.G.mySeat') == 'B', (C.moves(), A.moves()))
    check('alerts: quiet catch-up (no recap, no flash)', C.ev('() => !window.__WV.ui.recap && window.__flashes === 0'))
    check('alerts: link cleaned from the address bar', '?' not in C.page.url)
    C.shot('alert-link')
    r = play_one(C, rng); m = C.moves()
    ok = wait_moves(A, m, 15); time.sleep(0.2)
    check('alerts: move from the link copy reaches the host', r and ok and A.hash() == C.hash())
    B.page.reload(); B.page.wait_for_function('() => window.__WV.G', timeout=10000)
    ok = wait_moves(B, m, 15); time.sleep(0.2)
    check('alerts: original copy catches up when reopened', ok and B.hash() == A.hash(), (B.moves(), A.moves()))
    urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/__clear' % RELAY_PORT, data=b'', method='POST')).read()
    D = Phone(new_ctx(browser), 'D3'); D.page.goto(click)
    ok = wait_moves(D, A.moves(), 20); time.sleep(0.3)
    check('alerts: after relay expiry a new copy recovers via catch-up request', ok and D.hash() == A.hash(), (D.moves(), A.moves()))
    no_errors('alerts', A, B, C, D)
    for p in (A, B, C, D): p.ctx.close()

def t_relay(browser):
    """The game relay: a dropped connection comes back by itself and fetches only what it missed; a relay that has
    forgotten the game (as on the switch from ntfy.sh, or after 30 quiet days) is refilled by the phones, so a reload
    and a resume by code on a new device still work."""
    A = Phone(new_ctx(browser), 'A6'); B = Phone(new_ctx(browser), 'B6'); rng = random.Random(21)
    code = host_online(A, 'Ana'); join_code(B, 'Ben', code)
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    ok = play_two(A, B, rng, 5, label='relay'); check('relay: first moves in step', ok)
    topic = A.ev('() => window.__WV.NET.topicOf(window.__WV.G.gid)')
    check('relay: both phones hold a socket', len(RELAY.sockets(topic)) == 2, len(RELAY.sockets(topic)))
    RELAY.drop(topic)
    A.page.wait_for_function('() => window.__WV.NET.status === "online"', timeout=15000)
    B.page.wait_for_function('() => window.__WV.NET.status === "online"', timeout=15000)
    check('relay: both reconnect after a dropped connection', len(RELAY.sockets(topic)) == 2)
    ok = play_two(A, B, rng, 5, label='relay'); check('relay: moves flow again after reconnecting', ok)
    # the relay forgets the game; B closes and reopens it: A answers B's catch-up request
    RELAY.clear(); n = A.moves()
    B.page.reload(); B.page.wait_for_function('() => window.__WV.G && window.__WV.NET.status === "online"', timeout=15000); bar(B)
    ok = play_two(A, B, rng, 4, label='relay'); check('relay: play continues after the relay forgot the game', ok and A.moves() > n)
    check('relay: a reload on the same game in step', A.hash() == B.hash())
    # each move re-posts the snapshot, so a new device can resume by code even after the relay forgot
    B.ctx.close()
    C = Phone(new_ctx(browser), 'C6'); join_code(C, 'Cyd', code, seat=False)
    # it asks which player you are (a game under way never seats a phone by guessing)
    try: C.page.wait_for_selector('[data-act=resumeas][data-s=B]', timeout=20000); ok = True
    except Exception: ok = False
    labels = C.page.locator('[data-act=resumeas],[data-act=joinnew]').all_inner_texts()
    check('relay: after the relay forgot, a new device asks which player it is', ok and any('Ana' in l for l in labels) and any('Ben' in l for l in labels) and not C.page.locator('[data-act=joinnew]').count(), (labels, C.ev('() => window.__WV.G && [window.__WV.G.mySeat, window.__WV.G.role]')))
    if ok: C.click('[data-act=resumeas][data-s=B]'); wait_moves(C, A.moves(), 10); time.sleep(0.6)
    check('relay: resume by code on a new device after the relay forgot', ok and C.hash() == A.hash() and C.moves() == A.moves(), (ok, C.moves(), A.moves(), C.hash(), A.hash(), C.ev('() => window.__WV.G && [window.__WV.G.mySeat, window.__WV.G.role]')))
    check('relay: names unchanged after the resume', A.ev('() => window.__WV.G.names') == C.ev('() => window.__WV.G.names') == {'A': 'Ana', 'B': 'Ben'}, (A.ev('() => window.__WV.G.names'), C.ev('() => window.__WV.G.names')))
    check('relay: messages reached the relay as one game topic', topic.startswith('windvale-' + code + '-'), topic)
    no_errors('relay', A, C); A.ctx.close(); C.ctx.close()

def t_seat(browser):
    """Taking over a side of a two-player game under way on a new phone with another name: it asks which player it is,
    keeps both names, and play goes on after the old phone closes; after the relay forgot the game too (local only).
    A fresh invite still joins without asking."""
    A = Phone(new_ctx(browser), 'A7'); B = Phone(new_ctx(browser), 'B7'); rng = random.Random(33)
    code = host_online(A, 'Ana'); join_code(B, 'Ben', code)
    check('seat: a fresh invite joins as the guest without asking', B.ev('() => window.__WV.G.mySeat') == 'B' and not B.visible('[data-act=resumeas]'))
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    ok = play_two(A, B, rng, 5, label='seat'); check('seat: first moves in step', ok)
    names = lambda ph: ph.ev('() => window.__WV.G.names')
    def ask(ph, name):
        join_code(ph, name, code, seat=False)
        ph.page.wait_for_selector('[data-act=resumeas][data-s=B]', timeout=20000)
        return ph.page.locator('[data-act=resumeas],[data-act=joinnew]').all_inner_texts()
    C = Phone(new_ctx(browser), 'C7'); labels = ask(C, 'Cyd')
    check('seat: the picker names both players, no new seat', any('Ana' in l for l in labels) and any('Ben' in l for l in labels) and len(labels) == 2, labels)
    time.sleep(0.8); C.shot('seat-picker')
    C.click('[data-act=resumeas][data-s=A]')
    C.page.wait_for_function('() => window.__WV.G.mySeat === "A"', timeout=10000)
    wait_moves(C, A.moves()); time.sleep(0.6)
    check('seat: the new phone is in step', C.hash() == A.hash(), (C.hash(), A.hash()))
    check('seat: the new phone holds the host seat', C.ev('() => window.__WV.G.role') == 'host')
    check('seat: names unchanged on every phone', names(A) == names(B) == names(C) == {'A': 'Ana', 'B': 'Ben'}, (names(A), names(B), names(C)))
    errs = A.errors[:]; A.ctx.close()
    ok = play_two(C, B, rng, 4, label='seat-new'); check('seat: the new phone and the guest play on', ok)
    if not LIVE:
        RELAY.clear()
        D = Phone(new_ctx(browser), 'D7'); labels = ask(D, 'Dee')
        check('seat: after the relay forgot, the picker still names both players', any('Ana' in l for l in labels) and any('Ben' in l for l in labels) and len(labels) == 2, labels)
        D.click('[data-act=resumeas][data-s=B]')
        D.page.wait_for_function('() => window.__WV.G.mySeat === "B"', timeout=10000)
        wait_moves(D, C.moves()); time.sleep(0.6)
        check('seat: that phone catches up on every move', D.hash() == C.hash() and D.moves() == C.moves(), (D.moves(), C.moves()))
        errs += B.errors; B.ctx.close()
        ok = play_two(C, D, rng, 4, label='seat-forgot'); check('seat: play goes on with two replacement phones', ok)
        check('seat: names still unchanged', names(C) == names(D) == {'A': 'Ana', 'B': 'Ben'}, (names(C), names(D)))
        no_errors('seat', C, D); D.ctx.close()
    else: errs += B.errors; B.ctx.close(); no_errors('seat', C)
    check('seat: no console errors on the old phones', not errs, errs[:5])
    C.ctx.close()

def t_reopen(pw):
    d = tempfile.mkdtemp(prefix='wv-persist-'); rng = random.Random(9)
    mk = lambda: (pw.webkit.launch_persistent_context(d, headless=True, viewport=PHONE, service_workers='block') if WEBKIT else
                  pw.chromium.launch_persistent_context(d, channel='chrome', headless=True, viewport=PHONE, service_workers='block', args=GPU))
    ctx = mk(); ctx.add_init_script(INIT); ph = Phone(ctx, 'persist')
    ph.page.goto(URL); ph.click('[data-act=local]'); bar(ph)
    for _ in range(12): play_one(ph, rng)
    h = ph.hash(); n = ph.moves(); gid = ph.ev('() => window.__WV.G.gid'); ctx.close()
    ctx = mk(); ctx.add_init_script(INIT); ph = Phone(ctx, 'persist2'); ph.page.goto(URL)
    ph.page.wait_for_function('() => window.__WV.G', timeout=8000)
    check('reopen: game restored after closing the browser', ph.hash() == h and ph.moves() == n)
    check('reopen: pass screen shown for the player to move', ph.visible('.gate [data-act=gateok]'))
    bar(ph); ph.click('[data-act=menu]'); ph.click('[data-act=home]')
    check('reopen: home lists the saved game', ph.page.locator('[data-act=gopen][data-g="%s"]' % gid).count() == 1)
    ph.shot('home-saved')
    ph.click('[data-act=gopen][data-g="%s"]' % gid); dismiss(ph)
    check('reopen: open from the list', ph.hash() == h)
    no_errors('reopen', ph); ctx.close(); shutil.rmtree(d, ignore_errors=True)

def t_offline(browser):
    # *.localhost counts as a secure origin, and the page only registers its service worker away from plain localhost / 127.x
    url = 'http://wv.localhost:%d/' % SITE_PORT
    ctx = browser.new_context(viewport=PHONE); ph = Phone(ctx, 'sw')
    ph.page.goto(url); ph.page.wait_for_function('() => navigator.serviceWorker.ready.then(() => true)', timeout=15000)
    ph.page.reload(); ph.page.wait_for_function('() => !!navigator.serviceWorker.controller', timeout=10000); time.sleep(1.5)
    ctx.set_offline(True); ph.page.reload(); time.sleep(1.5)
    check('offline: page loads from the service worker cache', ph.visible('[data-act=local]'))
    check('offline: 3D island still drawn offline', ph.ev('() => window.__WV.W.ready'))
    check('offline: sound library cached', ph.ev('() => typeof ggwave_factory === "function"'))
    ctx.close()

# ---- sound: real ggwave chirps fed to a fake microphone ----
def wav_write(path, samples, rate=48000):
    data = b''.join(struct.pack('<h', max(-32767, min(32767, int(s * 32767)))) for s in samples)
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16) + b'data' + struct.pack('<I', len(data)) + data)
def chirp_wav(page, texts, path, proto):
    out = []
    for t in texts:
        f = page.evaluate("""async ([t,proto]) => { const gg=await ggwave_factory(); const p=gg.getDefaultParameters(); p.sampleRateInp=48000; p.sampleRateOut=48000;
          const inst=gg.init(p); const w=gg.encode(inst,t,gg.ProtocolId[proto],50); return Array.from(new Float32Array(w.buffer.slice(w.byteOffset,w.byteOffset+w.byteLength))); }""", [t, proto])
        out += [0.0] * 24000 + f
    out += [0.0] * 48000
    wav_write(path, out)
def snd_ctx(pw, d, wav):
    args = GPU + ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--use-file-for-fake-audio-capture=' + wav, '--autoplay-policy=no-user-gesture-required',
            '--disable-audio-output']   # a virtual audio sink, so the test doesn't depend on this computer's speakers
    ctx = pw.chromium.launch_persistent_context(d, channel='chrome', headless=True, viewport=PHONE, args=args, service_workers='block', permissions=['microphone'])
    ctx.add_init_script(INIT)
    ctx.add_init_script("try{ if(!localStorage.getItem('windvale.prefs')) localStorage.setItem('windvale.prefs', JSON.stringify({seen:{primer:1}})); }catch(e){}")
    return ctx
def t_sound(pw, proto='GGWAVE_PROTOCOL_ULTRASOUND_FAST'):
    tmp = tempfile.mkdtemp(prefix='wv-snd-'); dA = os.path.join(tmp, 'A'); dB = os.path.join(tmp, 'B')
    silence = os.path.join(tmp, 'silence.wav'); wav_write(silence, [0.0] * 48000)
    A = Phone(snd_ctx(pw, dA, silence), 'sndA'); A.page.goto(URL); A.page.fill('#myname', 'Ana')
    A.ev('(p) => window.__WV.SND.setOpt("proto", p)', proto)
    A.click('[data-act=hostsnd]')
    try: A.page.wait_for_function('() => window.__WV.G && window.__WV.SND.started', timeout=15000)
    except Exception:
        print('SND STATE', A.ev('() => ({G:!!window.__WV.G, started:window.__WV.SND.started, err:window.__WV.SND.err})'), A.errors); raise
    bar(A); rng = random.Random(21)
    while A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'A': play_one(A, rng)
    nA = A.moves()
    A.page.wait_for_function('() => (window.__sndLog||[]).length >= 2 && !window.__WV.SND.sending && !window.__WV.SND.queued', timeout=30000)
    texts = A.ev('() => window.__sndLog'); hA = A.hash()
    check('sound: host chirped invite and moves', any(t.startswith('N') for t in texts) and sum(t.count('\nM') + t.startswith('M') for t in texts) >= nA, texts)
    wav = os.path.join(tmp, 'toB.wav'); chirp_wav(A.page, texts, wav, proto); A.ctx.close()
    B = Phone(snd_ctx(pw, dB, wav), 'sndB'); B.page.goto(URL); B.page.fill('#myname', 'Ben')
    B.ev('(p) => window.__WV.SND.setOpt("proto", p)', proto)
    B.click('[data-act=joinsnd]')
    try: B.page.wait_for_function('() => window.__WV.G && window.__WV.G.moves.length >= ' + str(nA), timeout=90000); got = True
    except Exception: got = False
    check('sound: guest joins by sound and receives all moves (%s)' % proto, got and B.hash() == hA, (B.moves(), B.ev('() => window.__WV.SND.diag()')))
    if not got: B.ctx.close(); return False
    time.sleep(0.5); bar(B); B.shot('sound-joined')
    play_one(B, rng)
    B.page.wait_for_function('() => (window.__sndLog||[]).length >= 1 && !window.__WV.SND.sending && !window.__WV.SND.queued', timeout=30000)
    btexts = B.ev('() => window.__sndLog'); hB = B.hash()
    check('sound: quick-resend button shown while sound is on', B.visible('[data-act=qresend]'))
    wav2 = os.path.join(tmp, 'toA.wav'); chirp_wav(B.page, btexts, wav2, proto); no_errors('sound guest', B); B.ctx.close()
    A = Phone(snd_ctx(pw, dA, wav2), 'sndA2'); A.page.goto(URL); A.page.wait_for_function('() => window.__WV.G', timeout=8000)
    dismiss(A); A.click('[data-act=soundon]')
    try: A.page.wait_for_function('() => window.__WV.G.moves.length >= ' + str(nA + 1), timeout=60000); ok = True
    except Exception: ok = False
    check('sound: host hears the guest reply and move', ok and A.hash() == hB, (A.moves(), A.ev('() => window.__WV.SND.diag()')))
    check('sound: host learned guest name by sound', A.ev('() => window.__WV.G.names.B') == 'Ben')
    no_errors('sound host', A); A.ctx.close(); shutil.rmtree(tmp, ignore_errors=True)
    return ok

# ---- three to five players ----
def seat_phone(phs):
    a = phs[0].ev('() => window.__WV.E.actor(window.__WV.S)')
    for p in phs:
        if p.ev('() => window.__WV.G.mySeat') == a: return p
    return None
def play_many(phs, rng, turns, label='multi', undo_at=()):
    """Play on whichever phone holds the seat to play; every other phone must receive each move."""
    for i in range(turns):
        if phs[0].ev('() => window.__WV.S.phase') != 'play': break
        if i in undo_at:
            last = phs[0].ev('() => window.__WV.S.by'); me = next((p for p in phs if p.ev('() => window.__WV.G.mySeat') == last), None)
            if me and me.ev('() => window.__WV.canUndo()'):
                n0 = me.moves(); bar(me); me.click('[data-act=undo]'); me.click('[data-act=undook]')
                for p in phs:
                    if p is not me: wait_moves(p, n0 + 1)
                time.sleep(0.3); hs = [p.hash() for p in phs]
                check(label + ': take-back reaches every phone', len(set(hs)) == 1, hs); continue
        me = seat_phone(phs)
        if not me: return check(label + ': the seat to play is held (turn %d)' % i, False)
        n0 = me.moves()
        if not play_one(me, rng): me.shot('fail-%s-%d' % (label, i)); return check(label + ': move %d registered' % i, False)
        for p in phs:
            if p is not me and not wait_moves(p, n0 + 1, 15): return check(label + ': move %d reached %s' % (i, p.name), False, (p.moves(), n0 + 1))
    time.sleep(0.4); hs = [p.hash() for p in phs]
    return check(label + ': %d phones in step (%s)' % (len(phs), hs[0]), len(set(hs)) == 1, hs)
def t_multi(browser):
    rng = random.Random(33)
    # pass and play with four
    L = Phone(new_ctx(browser), 'L4'); L.page.goto(URL); L.page.fill('#myname', 'Ana')
    L.click('[data-act=nplay][data-n="4"]'); L.click('[data-act=local]')
    L.page.wait_for_selector('#rnD', timeout=5000)
    for s_, n_ in zip('ABCD', ['Ana', 'Ben', 'Cy', 'Dee']): L.page.fill('#rn' + s_, n_)
    L.click('[data-act=rename]')
    check('multi: four player chips', L.page.locator('.chips2.n4 .pchip').count() == 4)
    check('multi: names saved', L.ev('() => Object.values(window.__WV.S.names).join()') == 'Ana,Ben,Cy,Dee')
    order = []
    for i in range(9): order.append(L.ev('() => window.__WV.S.cur')); play_one(L, rng)
    check('multi: pass and play goes round the four seats', ''.join(order) == 'ABCDABCDA', order)
    check('multi: pass screen names the next player', L.ev('() => window.__WV.ui.gate') == L.ev('() => window.__WV.S.cur'))
    L.shot('multi-local4-gate'); bar(L); time.sleep(0.6); L.shot('multi-local4')
    for _ in range(220):
        if L.ev('() => window.__WV.S.phase') != 'play': break
        play_one(L, rng)
    time.sleep(3.5)
    check('multi: four-player game ends with a score column for each player', L.ev('() => window.__WV.S.phase') == 'over' and L.page.locator('table.score.n4 tr.tot td').count() == 5)
    L.shot('multi-over4'); no_errors('multi pass and play', L); L.ctx.close()
    # online with three: the third player joins late, mid-game
    A = Phone(new_ctx(browser), 'A3'); B = Phone(new_ctx(browser), 'B3'); C = Phone(new_ctx(browser), 'C3')
    A.page.goto(URL); A.page.fill('#myname', 'Ana'); A.click('[data-act=nplay][data-n="3"]'); A.click('[data-act=hostnet]'); bar(A)
    code = A.ev('() => window.__WV.G.gid')
    check('multi: hosted game has three seats', A.ev('() => window.__WV.S.seats.join("")') == 'ABC')
    check('multi: host sees who is still missing', 'waiting for 2 more' in A.page.locator('.banners').inner_text())
    join_code(B, 'Ben', code)
    check('multi: first guest gets seat B', B.ev('() => window.__WV.G.mySeat') == 'B')
    A.page.wait_for_function('() => window.__WV.G.names.B === "Ben"', timeout=15000)
    ok = play_many([A, B], rng, 2, label='multi-early')
    time.sleep(0.5); A.shot('multi-wait3')
    check('multi: everyone waits for the empty third seat', 'third player to join' in A.page.locator('.dockmain').inner_text(), A.page.locator('.dockmain').inner_text())
    C.page.goto(URL); C.page.fill('#myname', 'Cy'); C.click('[data-act=joinnet]'); C.page.fill('#jcode', code); C.click('[data-act=joingo]')
    try: C.page.wait_for_selector('[data-act=joinnew]', timeout=20000); okj = True
    except Exception: okj = False
    check('multi: a late joiner is offered the open seat', okj and C.page.locator('[data-act=resumeas]').count() == 2)
    C.shot('multi-latejoin')
    if okj: C.click('[data-act=joinnew]')
    try: C.page.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat === "C"', timeout=20000); okc = True
    except Exception: okc = False
    check('multi: late joiner gets seat C', okc, C.ev('() => window.__WV.G && [window.__WV.G.mySeat, window.__WV.G.awaitSeat]'))
    for p in (A, B): p.page.wait_for_function('() => window.__WV.G.names.C === "Cy"', timeout=15000)
    C.page.wait_for_function('() => window.__WV.G.names.B === "Ben" && window.__WV.G.names.A === "Ana"', timeout=15000)
    check('multi: every phone knows every name', True)
    play_many([A, B, C], rng, 14, undo_at=(4, 9))
    # presence is per seat: a turn alert skips only the players who are looking
    try: A.page.wait_for_function('() => window.__WV.NET.here("B") && window.__WV.NET.here("C")', timeout=20000); okp = True
    except Exception: okp = False
    check('multi: host sees both guests looking at the game', okp)
    C.ev('() => window.__hide(true)')
    try: A.page.wait_for_function('() => window.__WV.NET.here("B") && !window.__WV.NET.here("C")', timeout=10000); okp = True
    except Exception: okp = False
    check('multi: a hidden phone counts as away, the others still here', okp)
    C.ev('() => window.__hide(false)')
    bar(A); B.shot('multi-online3')
    # a fourth phone: the game is full, so it can only take over a seat (here: Cy moves to a new phone)
    D = Phone(new_ctx(browser), 'D3'); D.page.goto(URL); D.page.fill('#myname', 'Cy'); D.click('[data-act=joinnet]'); D.page.fill('#jcode', code); D.click('[data-act=joingo]')
    try: D.page.wait_for_selector('[data-act=resumeas][data-s=C]', timeout=20000); okd = True
    except Exception: okd = False
    check('multi: a full game offers only its three players', okd and D.page.locator('[data-act=resumeas]').count() == 3 and not D.page.locator('[data-act=joinnew]').count())
    if okd:
        D.click('[data-act=resumeas][data-s=C]'); time.sleep(1); C.ctx.close()
        check('multi: Cy carries on from a new phone', D.ev('() => window.__WV.G.mySeat') == 'C' and D.hash() == A.hash())
        ok = play_many([A, B, D], rng, 220)
        check('multi: three-player game plays to the end', ok and A.ev('() => window.__WV.S.phase') == 'over')
        time.sleep(4)
        same = len({p.ev('() => JSON.stringify([window.__WV.S.score, window.__WV.S.winner])') for p in (A, B, D)}) == 1
        check('multi: all three phones agree on the final scores', same)
        A.shot('multi-over3')
        no_errors('multi online', A, B, D)
    for p in (A, B, D): p.ctx.close()

# ---- expansions: on by default, a figure chosen through the interface, switched off for a plain game, carried to a second phone ----
READY = '() => window.__WV && window.__WV.W.ready'
def x_state(ph): return ph.ev('() => { const B = [...document.querySelectorAll("[data-act=xtog]")]; return B.map(b => b.getAttribute("aria-pressed") === "true"); }')
def special_spot(ph, kinds):
    return ph.ev("""(ks) => { const V=window.__WV, S=V.S; if (!S || S.phase!=='play' || !V.canAct()) return null;
      for (const c of V.placementsNow().list){ const fo=V.E.figureOptions(S, c.x, c.y, c.r); for (const k of ks) if (fo[k] && fo[k].length) return {x:c.x, y:c.y, r:c.r, k, f:fo[k][0]}; }
      return null; }""", kinds)
def ui_figure(ph, a):
    """A placement with a chosen figure: pick the spot, turn it, Place, tap the figure kind, tap the spot, confirm."""
    bar(ph)
    if not ph.ev('(a) => window.__WV.pickCell(a.x, a.y, null, -1)', a): raise Exception('spot not offered %s' % a)
    for _ in range(4):
        if ph.ev('() => window.__WV.ui.pick.r') == a['r']: break
        ph.click('[data-act=rotR]')
    ph.click('[data-act=placego]')
    kinds = ph.page.locator('[data-act=figkind]').count()
    ph.click('[data-act=figkind][data-k="%s"]' % a['k']); ph.click('[data-act=optpick][data-f="%d"]' % a['f'])
    ph.shot('figure-%s' % a['k']); ph.click('[data-act=commit]')
    return kinds
def last_fig(ph): return ph.ev('() => { const S=window.__WV.S, p=S.placed[S.placed.length - 1]; return p && p.m ? (p.m.k || "W") : null; }')

def t_options(browser):
    ph = Phone(new_ctx(browser), 'xp'); rng = random.Random(21)
    ph.page.goto(URL); ph.page.wait_for_function(READY, timeout=15000)
    check('expansions: four switches on the home screen, all on by default', x_state(ph) == [True, True, True, True], x_state(ph))
    check('expansions: home shows the tile count for the chosen set', '116 tiles' in ph.page.locator('#app').inner_text())
    ph.page.fill('#myname', 'Ana'); ph.click('[data-act=local]'); bar(ph)
    S = ph.ev('() => { const V=window.__WV, S=V.S, E=V.E; return {x:S.x, start:E.TYPES[S.placed[0].t].end, hand:E.TYPES[S.tile].x, total:E.total(S.x)}; }')
    check('expansions: a new game has every expansion, the spring laid first and a brook tile in hand', S['x'] == 15 and S['start'] == 'spring' and S['hand'] == 1 and S['total'] == 116, S)
    # a tall wanderer chosen with the figure buttons
    a = special_spot(ph, ['T'])
    if not check('expansions: a tall wanderer can be sent on the first turn', a, a): return
    m0 = ph.moves(); kinds = ui_figure(ph, a); wait_moves(ph, m0 + 1, 5)
    check('expansions: the figure row offers more than one kind', kinds >= 2, kinds)
    check('expansions: the tall wanderer stands on the tile', last_fig(ph) == 'T' and ph.ev('(s) => window.__WV.S.figs[s].T === 0', a and ph.ev('() => window.__WV.S.placed[window.__WV.S.placed.length - 1].m.s')), last_fig(ph))
    # then play on until a mason, goat or hermit can go out, and send it the same way
    done = None
    for i in range(70):
        if ph.ev('() => window.__WV.S.phase') != 'play': break
        b = special_spot(ph, ['H', 'M', 'G'])
        if b:
            m0 = ph.moves(); ui_figure(ph, b); wait_moves(ph, m0 + 1, 5); done = (b['k'], last_fig(ph)); break
        if not play_one(ph, rng): dismiss(ph); time.sleep(0.2)
    check('expansions: a mason, goat or hermit chosen through the interface lands on the board', done and done[0] == done[1], done)
    bar(ph); ph.click('[data-act=rules]'); time.sleep(0.3)
    txt = ph.page.locator('#layer').inner_text()
    check('expansions: the rules explain the expansions in play', all(w in txt for w in ('Brook', 'Hermit', 'Tavern', 'Mason')), txt[:200])
    bar(ph); ph.shot('xp-mid')
    # switch everything off for a plain game
    ph.click('[data-act=menu]'); ph.click('[data-act=home]'); time.sleep(0.3)
    for b in (1, 2, 4, 8): ph.click('[data-act=xtog][data-b="%d"]' % b)
    check('expansions: switches turn off', x_state(ph) == [False, False, False, False], x_state(ph))
    check('expansions: plain set shows 72 tiles', '72 tiles' in ph.page.locator('#app').inner_text())
    ph.click('[data-act=local]'); bar(ph)
    S = ph.ev('() => { const V=window.__WV, S=V.S, E=V.E; return {x:S.x || 0, start:S.placed[0].t, START:E.START, hand:E.TYPES[S.tile].x, total:E.total(S.x || 0), figs:!!S.figs}; }')
    check('expansions off: a plain game (72 tiles, usual start, no special figures)', S['x'] == 0 and S['start'] == S['START'] and S['hand'] == 0 and S['total'] == 72 and not S['figs'], S)
    rows = []
    for i in range(6):
        a = choose(ph, rng)
        if a is None: dismiss(ph); continue
        bar(ph); ph.ev('(a) => window.__WV.pickCell(a.x, a.y, a.r, -1)', a); ph.click('[data-act=placego]')
        if ph.ev('() => !!(window.__WV.ui.pick && window.__WV.ui.pick.stage === "wanderer")'):
            rows.append(ph.page.locator('[data-act=figkind]').count()); ph.click('[data-act=optpick][data-f="%d"]' % a['f']); ph.click('[data-act=commit]')
        time.sleep(0.15)
    check('expansions off: no figure kinds offered, just wanderers', rows and not any(rows), rows)
    ph.page.reload(); ph.page.wait_for_function(READY, timeout=15000); bar(ph)
    ph.click('[data-act=menu]'); ph.click('[data-act=home]'); time.sleep(0.3)
    check('expansions: the choice is remembered', x_state(ph) == [False, False, False, False], x_state(ph))
    no_errors('expansions', ph)
    # one expansion only, hosted online: the guest's game gets the same set
    for b in (8,): ph.click('[data-act=xtog][data-b="%d"]' % b)
    B = Phone(new_ctx(browser), 'xpB')
    code = host_online(ph, 'Ana'); join_code(B, 'Ben', code)
    ph.page.wait_for_function('() => window.__WV.G.joined', timeout=15000)
    xs = (ph.ev('() => window.__WV.S.x || 0'), B.ev('() => window.__WV.S.x || 0'))
    check('expansions online: the guest plays with the host\'s set (Market and Mason only)', xs == (8, 8), xs)
    ok = play_two(ph, B, rng, 10, label='expansions online')
    check('expansions online: plays in step', ok and ph.hash() == B.hash())
    no_errors('expansions online', ph, B); ph.ctx.close(); B.ctx.close()

# ---- the table device: no seat, everything public, every way to place a tile ----
def topic_lines(ph): return [l for m in RELAY.msgs.get(ph.ev('() => window.__WV.NET.topicOf(window.__WV.G.gid)'), []) for l in m['message'].split('\n')]
def table_join(ph, code, wait=True):
    ph.page.goto(URL); ph.page.wait_for_selector('[data-act=astable]'); ph.click('[data-act=astable]'); ph.page.fill('#jcode', code); ph.click('[data-act=joingo]')
    if wait: ph.page.wait_for_function('() => window.__WV.G && window.__WV.G.hostSeat', timeout=20000)
def same(phones, secs=15):
    t0 = time.time()
    while time.time() - t0 < secs:
        if len({(p.moves(), p.hash()) for p in phones}) == 1: return True
        time.sleep(0.1)
    return False
def raw_move(ph, r=0.0):
    """One move by the page's own act(), without the interface. Returns whether it was accepted."""
    return ph.ev("""(q) => { const V=window.__WV; if (!V.canAct()) return false; const L=V.placementsNow().list; if (!L.length) return false; const c=L[Math.floor(q*L.length)], n=V.G.moves.length;
      const o=V.E.meepleOptions(V.S,c.x,c.y,c.r); V.act({t:'place', x:c.x, y:c.y, r:c.r, f:o.length && q>.5 ? o[0] : -1}); return V.G.moves.length > n; }""", r)

def t_table(browser):
    RELAY.alerts.clear(); rng = random.Random(8)
    A = Phone(new_ctx(browser), 'A8'); B = Phone(new_ctx(browser), 'B8'); C = Phone(new_ctx(browser), 'C8'); T = Phone(new_ctx(browser, seen=False), 'T8')
    T.page.set_viewport_size({'width': 1180, 'height': 820})
    A.page.goto(URL); A.page.fill('#myname', 'Jeremiah'); A.click('[data-act=nplay][data-n="3"]'); A.click('[data-act=hostnet]'); bar(A)
    code = A.ev('() => window.__WV.G.gid')
    table_join(T, code)
    g = T.ev('() => { const G=window.__WV.G; return {n:G.n, x:G.x, table:G.table, seat:G.mySeat, wait:!!G.awaitSeat, names:G.names, start:window.__WV.S.placed[0].t === window.__WV.E.SPRING}; }')
    check('table: learns the player count, the expansions and the host from the code', g['n'] == 3 and g['x'] == 15 and g['start'] and g['names']['A'] == 'Jeremia', g)      # an invite carries 7 letters of a name
    check('table: has no seat and asks for none', g['table'] and not g['seat'] and not g['wait'] and not [l for l in topic_lines(T) if l[0] in 'HJ'], [l for l in topic_lines(T) if l[0] in 'HJ'])
    check('table: a card for every player, no question about who this is', T.page.locator('.tchip').count() == 3 and not T.page.locator('#layer .scrim').count())
    check('table: shows the code while seats are open', code in T.page.locator('.banners').inner_text())
    join_code(B, 'Benedict', code); C.page.goto(URL); C.page.fill('#myname', 'Cy'); C.click('[data-act=joinnet]'); C.page.fill('#jcode', code); C.click('[data-act=joingo]')
    C.page.wait_for_selector('[data-act=joinnew]', timeout=20000); C.click('[data-act=joinnew]'); C.page.wait_for_function('() => window.__WV.G.mySeat === "C"', timeout=15000)
    for p in (A, B, C): bar(p)
    try: T.page.wait_for_function('() => window.__WV.G.names.C === "Cy" && window.__WV.G.names.B.startsWith("Benedic")', timeout=10000); ok = True
    except Exception: ok = False
    check('table: learns the guests\' names, waits for nobody', ok and not T.page.locator('.banners .bar2').count(), T.ev('() => window.__WV.G.names'))
    check('table: no alert goes out while everyone looks, and none is ever its own', not RELAY.alerts and not [l for l in topic_lines(T) if l[0] == 'A' and l[6] not in 'ABC'])
    # a whole turn on the table through the interface, for the player to move; the phones follow quietly
    f0 = A.ev('() => window.__flashes')
    ok = play_one(T, rng); check('table: a turn played on it counts for the player to move', ok and same([A, B, C, T]) and A.ev('() => window.__WV.S.by') == 'A')
    check('table: my own turn from the table does not flash or recap on my phone', A.ev('() => window.__flashes') == f0 and not A.visible('.recap'), A.ev('() => window.__flashes'))
    check('table: it can take that move back', T.visible('[data-act=undo]'))
    check('table: and by now has the whole name', T.ev('() => window.__WV.G.names.A') == 'Jeremiah' and C.ev('() => window.__WV.G.names.A') == 'Jeremiah', C.ev('() => window.__WV.G.names'))
    raw_move(B); same([A, B, C, T])
    check('table: but not a move made on a phone', not T.visible('[data-act=undo]') and not T.ev('() => window.__WV.canUndo()'))
    raw_move(T); same([A, B, C, T]); T.click('[data-act=undo]'); T.click('[data-act=undook]')
    check('table: its take-back reaches every phone, the same player is to move', same([A, B, C, T]) and C.ev('() => window.__WV.S.cur') == 'C')
    check('table: no tips, coach or recap on it', not T.page.locator('.coach, .recap').count() and not T.ev('() => window.__WV.ui.toastQ.some(t => t.tip) || Object.keys(window.__WV.prefs.seen).length'), T.ev('() => window.__WV.prefs.seen'))
    T.click('[data-act=menu]'); menu = T.page.locator('.sheet').inner_text()
    check('table: its menu has no seat actions', not T.page.locator('[data-act=onephone],[data-act=takeover],[data-act=twophones],[data-act=askrematch],[data-act=rename],[data-p=flash]').count(), menu)
    T.click('#layer [data-act=link]'); check('table: connection says it is the table', 'this device is the table' in T.page.locator('.sheet').inner_text() and not T.page.locator('[data-act=talert]').count()); bar(T)
    # the next player gets an alert for a move made on the table
    B.click('[data-act=link]'); B.click('[data-act=talert]'); bar(B)
    T.page.wait_for_function('() => (window.__WV.G.alertIds || {}).B', timeout=10000)
    B.ev('() => window.__hide(true)'); time.sleep(0.6); RELAY.alerts.clear()
    for _ in range(9):
        if T.ev('() => window.__WV.S.cur') == 'B': break
        raw_move(T)
    t0 = time.time()
    while not RELAY.alerts and time.time() - t0 < 8: time.sleep(0.1)
    check('table: sends the next player\'s turn alert', RELAY.alerts and 's=B' in RELAY.alerts[-1]['click'], RELAY.alerts)
    B.ev('() => window.__hide(false)')
    # a tile half placed on the phone: another device plays that turn; then something that changes nothing arrives
    ph = {'A': A, 'B': B, 'C': C}
    same([A, B, C, T]); me = ph[T.ev('() => window.__WV.S.cur')]; bar(me)
    me.ev('() => { const V=window.__WV, c=[...V.placementsNow().cells.values()][0]; V.pickCell(c.x, c.y, null, -1); }')
    other = next(p for p in (A, B, C) if p is not me); other.ev('() => { const V=window.__WV; V.NET.publish(V.G.gid, [V.P.msgA(V.G, V.G.mySeat, "zzzzzzz1")]); }')
    try: me.page.wait_for_function('() => Object.values(window.__WV.G.alertIds || {}).includes("zzzzzzz1")', timeout=8000)
    except Exception: pass
    check('half-placed tile: stays when a message changes nothing in the game', me.ev('() => !!window.__WV.ui.pick') and me.visible('[data-act=placego]'))
    me.click('[data-act=placego]'); time.sleep(0.1); raw_move(T, 0.3); same([A, B, C, T])
    left = me.ev('() => { let n=0; window.__WV.W.scene.traverse(o => { if (o.isSprite && o.userData.f != null) n++; }); return [!!window.__WV.ui.pick, n]; }')
    check('half-placed tile: goes when that turn is played on another device', left == [False, 0] and not me.visible('[data-act=commit]') and 'Waiting for' in me.page.locator('.dockmain').inner_text(), left)
    # an old whole-game line can neither undo nor add moves on a device that is in the game
    n = T.moves(); h = T.hash()
    RELAY.add(T.ev('() => window.__WV.NET.topicOf(window.__WV.G.gid)'), 'S%sAf|Jeremiah|Old|Older|%s' % (code, '.'.join(T.ev('() => window.__WV.G.moves.slice(0, 2)'))))
    RELAY.add(T.ev('() => window.__WV.NET.topicOf(window.__WV.G.gid)'), 'S%sAf|Jeremiah|Old|Older|%s' % (code, '.'.join(T.ev('() => window.__WV.G.moves.concat(["u", "u"])'))))
    time.sleep(1.2); check('an old whole-game line changes nothing', all(p.moves() == n and p.hash() == h for p in (A, B, C, T)) and T.ev('() => window.__WV.G.names.B') != 'Old')
    # a finished game, and the rematch: the table follows without taking a seat
    for _ in range(400):
        if T.ev('() => window.__WV.S.phase') == 'over': break
        if not raw_move(T, rng.random()): time.sleep(0.1)
    ok = same([A, B, C, T], 30); check('table: plays on to the end, every device agrees', ok and T.ev('() => window.__WV.S.phase') == 'over', [(p.moves(), p.hash()) for p in (A, B, C, T)])
    try: T.page.wait_for_selector('.scrim [data-act=closeover]', timeout=20000); ok = True
    except Exception: ok = False
    check('table: the final result shows on it, without Rematch', ok and not T.page.locator('[data-act=rematch]').count()); T.shot('table-over')
    B.page.wait_for_selector('.scrim [data-act=rematch]', timeout=20000); B.click('.scrim [data-act=rematch]'); time.sleep(0.4)
    try: T.page.wait_for_function('(g) => window.__WV.G && window.__WV.G.gid !== g', arg=code, timeout=12000)
    except Exception: pass
    time.sleep(1)
    g = T.ev('() => { const G=window.__WV.G; return [G.gid, G.table, G.mySeat, !!G.awaitSeat, G.n, G.x]; }')
    check('table: follows the rematch as the table, with no seat', g == [B.ev('() => window.__WV.G.gid'), True, None, False, 3, 15] and not [l for l in topic_lines(T) if l[0] in 'H'], g)
    # both others tap Rematch: they join that new game instead of starting more
    for p in (A, C):
        p.page.wait_for_selector('[data-act=invjoin]', timeout=10000); p.ev('() => document.querySelector("[data-act=rematch], [data-act=showover]") && window.__WV.ui.overSeen'); p.ev('() => { const b=document.querySelector(".scrim [data-act=rematch]"); if (b) b.click(); else document.querySelector("[data-act=invjoin]").click(); }')
        try: p.page.wait_for_function('() => window.__WV.G.mySeat', timeout=15000)
        except Exception: pass
    check('rematch: tapping Rematch after someone else did joins theirs', len({p.ev('() => window.__WV.G.gid') for p in (A, B, C, T)}) == 1 and len({p.ev('() => window.__WV.G.mySeat') for p in (A, B, C)}) == 3, [p.ev('() => [window.__WV.G.gid, window.__WV.G.mySeat]') for p in (A, B, C)])
    # the same device opens that game as a player instead: it asks who
    T.click('[data-act=menu]'); T.click('[data-act=home]'); T.click('[data-act=joinnet]'); T.page.fill('#jcode', code); T.click('[data-act=joingo]')
    try: T.page.wait_for_selector('[data-act=resumeas]', timeout=20000); ok = True
    except Exception: ok = False
    check('table: Join or resume with the same code asks which player this is', ok and T.page.locator('[data-act=resumeas]').count() == 3)
    no_errors('table', A, B, C, T)
    for p in (A, B, C, T): p.ctx.close()

def t_seats(browser):
    """Five seats: four guests join at the same moment on a slow connection while the host already plays; then the host's page is shut when one joins."""
    names = ['Ana', 'Ben', 'Cy', 'Dee', 'Eve']; ps = [Phone(new_ctx(browser), n) for n in names]; A = ps[0]
    for p, n in zip(ps, names): p.page.goto(URL); p.page.fill('#myname', n)
    A.click('[data-act=nplay][data-n="5"]'); A.click('[data-act=hostnet]'); bar(A); code = A.ev('() => window.__WV.G.gid')
    T = Phone(new_ctx(browser), 'T9'); table_join(T, code)
    RELAY.lag = 0.3
    for p in ps[1:]:
        p.click('[data-act=joinnet]'); p.page.fill('#jcode', code)
        p.ev('() => { setTimeout(() => document.querySelector("[data-act=joingo]").click(), 700); window.__new = setInterval(() => { const b = document.querySelector("[data-act=joinnew]"); if (b) b.click(); if (window.__WV.G && window.__WV.G.mySeat) clearInterval(window.__new); }, 30); }')
    raw_move(A); time.sleep(0.5); raw_move(T)
    ok = True
    for p in ps[1:]:
        try: p.page.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=25000)
        except Exception: ok = False
    RELAY.lag = 0
    seats = [p.ev('() => window.__WV.G && window.__WV.G.mySeat') for p in ps]
    check('seats: four join at once while the host starts: everyone has a seat of their own', ok and sorted(map(str, seats)) == list('ABCDE'), seats)
    want = {s: n for s, n in zip(seats, names)}
    try:
        for p in ps + [T]: p.page.wait_for_function('(w) => Object.keys(w).every(s => window.__WV.G.names[s] === w[s])', arg=want, timeout=12000)
        ok = True
    except Exception: ok = False
    check('seats: every device, the table too, has every name on the right seat', ok, [p.ev('() => window.__WV.G.names') for p in ps + [T]])
    ok = same(ps + [T], 20); check('seats: all in step, the early moves included', ok and A.moves() >= 2, [(p.moves(), p.hash()) for p in ps + [T]])
    by = dict(zip(seats, ps))
    for _ in range(6): raw_move(by[A.ev('() => window.__WV.S.cur')], 0.7); same(ps + [T])
    check('seats: six more turns, each on its own phone', same(ps + [T]) and A.moves() >= 8, [p.moves() for p in ps + [T]])
    X = Phone(new_ctx(browser), 'X9'); X.page.goto(URL); X.page.fill('#myname', 'Xan'); X.click('[data-act=joinnet]'); X.page.fill('#jcode', code); X.click('[data-act=joingo]')
    X.page.wait_for_selector('[data-act=resumeas]', timeout=20000)
    check('seats: a sixth phone is offered no new seat', X.page.locator('[data-act=resumeas]').count() == 5 and not X.page.locator('[data-act=joinnew]').count())
    no_errors('seats', *ps, T, X)
    for p in ps + [T, X]: p.ctx.close()
    # the host is away when a guest asks for a seat, and the guest closes the game before the answer: it still gets one
    A = Phone(new_ctx(browser), 'A9'); B = Phone(new_ctx(browser), 'B9'); C = Phone(new_ctx(browser), 'C9')
    A.page.goto(URL); A.page.fill('#myname', 'Ana'); A.click('[data-act=nplay][data-n="3"]'); A.click('[data-act=hostnet]'); bar(A); code = A.ev('() => window.__WV.G.gid')
    time.sleep(0.4); A.page.goto('about:blank')
    B.page.goto(URL); B.page.fill('#myname', 'Ben'); B.click('[data-act=joinnet]'); B.page.fill('#jcode', code)
    B.ev("() => { const f = window.fetch; window.fetch = (u, o) => o && o.method === 'POST' && /\\nH|^H/.test(o.body || '') ? Promise.reject(new Error('lost')) : f(u, o); }"); B.click('[data-act=joingo]')
    B.page.wait_for_function('() => window.__WV.G && window.__WV.G.awaitSeat', timeout=15000); check('seats: a guest waits while the host is away', 'Joining' in B.page.locator('.dockmain').inner_text())
    B.page.reload(); time.sleep(0.5); A.page.goto(URL)
    try: B.page.wait_for_function('() => window.__WV.G.mySeat === "B"', timeout=15000); ok = True
    except Exception: ok = False
    check('seats: a request that never got out is sent again when the guest reopens', ok, B.ev('() => window.__WV.G && [window.__WV.G.awaitSeat, window.__WV.G.mySeat]'))
    # a three-player pass-and-play game whose players never got names, moved to separate phones: newcomers get the unnamed seats
    C.page.goto(URL); C.page.fill('#myname', 'Cy'); C.click('[data-act=nplay][data-n="3"]'); C.click('[data-act=local]'); bar(C); raw_move(C); bar(C); raw_move(C); bar(C)
    C.click('[data-act=menu]'); C.click('[data-act=upgrade]'); C.click('[data-act=upgo]'); code = C.ev('() => window.__WV.G.gid')
    B.page.goto(URL); bar(B); B.click('[data-act=menu]'); B.click('[data-act=home]'); B.click('[data-act=joinnet]'); B.page.fill('#jcode', code); B.click('[data-act=joingo]')
    try: B.page.wait_for_selector('[data-act=joinnew]', timeout=20000); B.click('[data-act=joinnew]'); B.page.wait_for_function('() => window.__WV.G.mySeat === "B"', timeout=15000); ok = True
    except Exception: ok = False
    check('seats: unnamed seats of a one-phone game are open to newcomers', ok and same([B, C]), B.ev('() => window.__WV.G && [window.__WV.G.gid, window.__WV.G.mySeat]'))
    no_errors('seats 2', A, B, C)
    for p in (A, B, C): p.ctx.close()

def t_calm(browser):
    """Small things that used to be lost or jump: typed text, an open sheet's place, a double click, old notices, invites after leaving."""
    A = Phone(new_ctx(browser), 'Aa'); B = Phone(new_ctx(browser), 'Ba')
    A.page.goto(URL); A.page.fill('#myname', 'Ana'); A.page.click('summary:has-text("Options")'); A.click('[data-act=gfx][data-q=low]')
    check('calm: a typed name survives a change of options', A.page.input_value('#myname') == 'Ana' and A.ev('() => document.querySelector("details.adv").open'))
    top = A.ev('() => { const h=document.querySelector(".home"); h.scrollTop = 200; return h.scrollTop; }'); A.ev('() => document.querySelector("[data-act=xtog]").click()'); A.ev('() => document.querySelector("[data-act=xtog]").click()')
    check('calm: the home page keeps its place', top > 0 and A.ev('() => document.querySelector(".home").scrollTop') == top, top)
    A.click('[data-act=hostnet]'); bar(A); code = A.ev('() => window.__WV.G.gid'); join_code(B, 'Ben', code); A.page.wait_for_function('() => window.__WV.G.joined'); bar(A); bar(B)
    B.click('[data-act=rules]'); time.sleep(0.4)
    s0 = B.ev('() => { const d=[...document.querySelectorAll(".sheet details")]; d[1].open = true; d[2].open = true; const s=document.querySelector(".sheet"); s.scrollTop = 260; return s.scrollTop; }')
    raw_move(A); same([A, B]); time.sleep(0.2)
    r = B.ev('() => { const s=document.querySelector(".sheet"); return s && [s.scrollTop, [...s.querySelectorAll("details")].filter(d => d.open).length >= 3, document.querySelector(".scrim").classList.contains("still")]; }')
    check('calm: a move arriving leaves the open rules where they were', r and abs(r[0] - s0) < 2 and r[1] and r[2], (s0, r)); bar(B)
    # a double click on “Place it here” must not skip the choice of a wanderer
    B.ev('() => { const V=window.__WV, c=V.placementsNow().list.find(c => V.E.meepleOptions(V.S, c.x, c.y, c.r).length); V.pickCell(c.x, c.y, c.r, -1); }'); n = B.moves()
    B.page.locator('[data-act=placego]').dblclick(); time.sleep(0.2)
    check('calm: a double click on Place stops at the wanderer choice', B.moves() == n and B.visible('[data-act=commit]')); time.sleep(0.5)
    B.click('[data-act=commit]'); check('calm: and then it can be placed', B.moves() == n + 1); same([A, B])
    # one phone for a while, then two again: reopening the game later shows no old notices about it
    A.click('[data-act=menu]'); A.click('[data-act=onephone]'); B.page.wait_for_function('() => window.__WV.G.oneSeat'); bar(A)
    A.click('[data-act=menu]'); A.click('[data-act=twophones]'); B.page.wait_for_function('() => !window.__WV.G.oneSeat'); bar(A)
    B.page.reload(); seen = set(); t0 = time.time()
    while time.time() - t0 < 4: seen |= set(B.page.locator('.toast').all_inner_texts()); time.sleep(0.1)
    check('calm: reopening shows no old “watching” notices', not any('Watching' in s or 'Two phones' in s for s in seen), seen)
    # both devices of one player at the same instant: one move counts, everywhere the same, and the loser says so
    B2 = Phone(new_ctx(browser), 'B2'); join_code(B2, 'Ben', code, seat=False); B2.page.wait_for_selector('[data-act=resumeas][data-s=B]', timeout=20000); B2.click('[data-act=resumeas][data-s=B]'); same([A, B, B2])
    told = []
    while A.ev('() => !!window.__WV.S.bk'): raw_move(A) or raw_move(B); same([A, B, B2])       # past the brook, where a tile has many spots
    for k in range(4):
        same([A, B, B2])
        if A.ev('() => window.__WV.S.cur') == 'A': raw_move(A, 0.2 * k); same([A, B, B2])
        time.sleep(0.6); RELAY.lag = 0.3; B.ev('() => { window.__WV.ui.quietUntil = 0; }'); B2.ev('() => { window.__WV.ui.quietUntil = 0; }')
        for p, q in ((B, 0.05 + 0.2 * k), (B2, 0.95 - 0.2 * k)): p.ev("""(q) => { const V=window.__WV; setTimeout(() => { if (!V.canAct()) return; const L=V.placementsNow().list, c=L[Math.floor(q*L.length)]; V.act({t:'place', x:c.x, y:c.y, r:c.r, f:-1}); }, 250); }""", q)
        time.sleep(1.6); RELAY.lag = 0; told.append([p.ev('() => { const n=window.__WV.ui.toastQ.filter(t => t.t === "Already played").length; window.__WV.ui.toastQ.length = 0; return n; }') for p in (A, B, B2)])
    ok = same([A, B, B2]); gh = [p.ev("""() => { const V=window.__WV, my=V.canAct() && V.S.phase === 'play', want=my ? [...V.placementsNow().cells.keys()].sort().join(' ') : ''; const got=[]; V.W.scene.traverse(o => { if (o.userData.cell) got.push(o.userData.cell.x + ',' + o.userData.cell.y); }); return want === got.sort().join(' '); }""") for p in (A, B, B2)]
    check('conflict: two devices of one player at once: the same game everywhere, the right squares glow', ok and all(gh) and not any(p.ev('() => window.__WV.G.warn') for p in (A, B, B2)), ([(p.moves(), p.hash()) for p in (A, B, B2)], gh))
    check('conflict: the device whose move went says so, the others say nothing', any(sum(t) for t in told) and all(t[0] == 0 and sum(t) <= 1 for t in told), told)
    # three players tap Rematch at the same instant: one new game, a seat each
    ps = [Phone(new_ctx(browser), 'R%d' % i) for i in range(3)]; H = ps[0]
    for p, n in zip(ps, ('Ana', 'Ben', 'Cy')): p.page.goto(URL); p.page.fill('#myname', n)
    H.click('[data-act=nplay][data-n="3"]'); H.click('[data-act=hostnet]'); bar(H); code3 = H.ev('() => window.__WV.G.gid')
    for p in ps[1:]:
        p.click('[data-act=joinnet]'); p.page.fill('#jcode', code3); p.click('[data-act=joingo]')
        p.page.wait_for_function('() => { const b=document.querySelector("[data-act=joinnew]"); if (b) b.click(); return window.__WV.G && window.__WV.G.mySeat; }', timeout=20000)
    for p in ps: raw_move(p, 0.3); same(ps)
    for p in ps: bar(p); p.click('[data-act=menu]'); p.click('#layer [data-act=askrematch]')
    for p in ps: p.ev('() => { setTimeout(() => document.querySelector("[data-act=confirmok]").click(), 400); }')
    t0 = time.time(); gs = []
    while time.time() - t0 < 25:
        gs = [p.ev('() => window.__WV.G && [window.__WV.G.gid, window.__WV.G.mySeat]') for p in ps]
        if all(gs) and len({g[0] for g in gs}) == 1 and gs[0][0] != code3 and len({g[1] for g in gs}) == 3 and None not in [g[1] for g in gs]: break
        time.sleep(0.2)
    check('rematch: three tap it at the same instant: one new game, a seat each', len({g[0] for g in gs}) == 1 and gs[0][0] != code3 and sorted(str(g[1]) for g in gs) == ['A', 'B', 'C'], gs)
    for p in ps: bar(p)
    for _ in range(4): any(raw_move(p, 0.2) for p in ps); same(ps)
    check('rematch: and it plays', same(ps) and H.moves() >= 3, [p.moves() for p in ps]); no_errors('rematch', *ps)
    for p in ps: p.ctx.close()
    # leaving while a code is being looked up: nothing from it turns up in the next game
    B.click('[data-act=menu]'); B.click('[data-act=home]')
    B.click('[data-act=joinnet]'); B.page.fill('#jcode', 'aaaa1'); B.click('[data-act=joingo]'); B.click('[data-act=joincancel]')
    check('calm: a cancelled code leaves nothing behind', B.ev('() => !window.__WV.G && !window.__WV.games.aaaa1'))
    no_errors('calm', A, B, B2)
    for p in (A, B, B2): p.ctx.close()

# ---------------- Pocket Table: deleting from its home page, and its own sound settings (games-ios/docs/LAYOUT.md sections 4 and 5) ----------------
# The app's bridges, standing in: they only keep what the page sends, in window.__sent.
APP = """(() => { window.__sent = []; const h = n => ({postMessage: m => { try { window.__sent.push([n, JSON.parse(JSON.stringify(m))]); } catch (_) {} }});
  window.webkit = {messageHandlers: {app: h('app'), nearby: h('nearby')}}; })();"""
# Counts what a page does that ?applist / ?appdelete must not: storage writes (by key), connections, sound, WebGL, frames, a service
# worker; and the tones the sound effects make (oscillators made, and those stopped early with stop()).
WATCH = """(() => { const F = window.__did = {set: [], ws: 0, fetch: 0, xhr: 0, audio: 0, gl: 0, raf: 0, sw: 0, osc: 0, hushed: 0}, SP = Storage.prototype;
  const si = SP.setItem, ri = SP.removeItem, cl = SP.clear;
  SP.setItem = function(k, v){ F.set.push(k); return si.call(this, k, v); }; SP.removeItem = function(k){ F.set.push('-' + k); return ri.call(this, k); }; SP.clear = function(){ F.set.push('*'); return cl.call(this); };
  const WS = window.WebSocket; window.WebSocket = function(...a){ F.ws++; return new WS(...a); };
  const fe = window.fetch; window.fetch = function(...a){ F.fetch++; return fe.apply(this, a); };
  const xo = XMLHttpRequest.prototype.open; XMLHttpRequest.prototype.open = function(...a){ F.xhr++; return xo.apply(this, a); };
  const AC = window.AudioContext; window.AudioContext = class extends AC { constructor(...a){ super(...a); F.audio++; } };
  const co = BaseAudioContext.prototype.createOscillator; BaseAudioContext.prototype.createOscillator = function(...a){ F.osc++; return co.apply(this, a); };
  const os = OscillatorNode.prototype.stop; OscillatorNode.prototype.stop = function(...a){ if (!a.length) F.hushed++; return os.apply(this, a); };
  const gc = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function(t, ...a){ if (/webgl/.test(t)) F.gl++; return gc.call(this, t, ...a); };
  const ra = window.requestAnimationFrame; window.requestAnimationFrame = function(f){ F.raf++; return ra.call(window, f); };
  if (navigator.serviceWorker){ const r = navigator.serviceWorker.register.bind(navigator.serviceWorker); navigator.serviceWorker.register = (...a) => { F.sw++; return r(...a); }; } })();"""
DUMP = "() => JSON.stringify(Object.fromEntries(Object.keys(localStorage).sort().map(k => [k, localStorage.getItem(k)])))"
STOPPED = ('appdelete:', 'applist:')          # how ?appdelete and ?applist stop the page, on purpose
def app_ctx(browser, audio=None, app=True, player=None, saved=None):
    ctx = new_ctx(browser)
    if saved is not None: ctx.add_init_script("if(!localStorage.getItem('windvale.name')) localStorage.setItem('windvale.name', %s)" % json.dumps(json.dumps(saved)))
    if app: ctx.add_init_script(APP)
    if audio is not None: ctx.add_init_script('window.__appAudio=' + json.dumps(audio))
    if player is not None: ctx.add_init_script('window.__appPlayer=' + json.dumps(player))
    ctx.add_init_script(WATCH); return ctx
def app_phone(ctx, q='', name='app', ready=True):
    ph = Phone(ctx, name) if not ctx.pages else None
    if ph is None:                                    # another page of the same device (same storage), in a new tab
        ph = Phone.__new__(Phone); ph.ctx, ph.name, ph.errors, ph.page = ctx, name, [], ctx.new_page()
        ph.page.on('console', lambda m: m.type == 'error' and not NOISE.search(m.text) and ph.errors.append(m.text)); ph.page.on('pageerror', lambda e: ph.errors.append('pageerror: ' + str(e)))
    ph.page.goto(URL + q)
    if ready: ph.page.wait_for_function('() => window.__WV && window.__WV.W.ready', timeout=15000)
    return ph
def app_errors(ph): return [e for e in ph.errors if not any(x in e for x in STOPPED)]
def sent(ph, op=None): return [m for m in ph.ev('() => window.__sent || []') if op is None or (m[1] or {}).get('op') == op]
def ids(m): return sorted(e['id'] for e in m[1]['list'])
def two_games(ph):
    """A game on one device and one hosted nearby, each left for the home screen: their codes."""
    ph.page.fill('#myname', 'Ana'); ph.click('[data-act=local]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home'); local = ph.ev('() => window.__WV.G.gid'); ph.ev('() => window.__WV.goHome()')
    ph.click('[data-act=hostnear]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home'); near = ph.ev('() => window.__WV.G.gid'); ph.ev('() => window.__WV.goHome()')
    return local, near
def t_app_delete(browser):
    ctx = app_ctx(browser); ph = app_phone(ctx); local, near = two_games(ph); time.sleep(0.4)
    check('app: a game on one device and one hosted nearby saved', ph.ev('() => Object.keys(window.__WV.games).length') == 2 and ph.ev(f'() => JSON.parse(localStorage.getItem("near.gids")).includes("{near}")'))
    og = sent(ph, 'ongoing'); check('app: every list it tells says it can delete', og and all(m[1].get('canDelete') is True for m in og), og[-1:]); check('app: the last list has both', og and ids(og[-1]) == sorted([local, near]), og[-1:])
    check('app: an unknown code is not deleted', ph.ev('() => window.__deleteSaved("zzzzz")') is False and ph.ev('() => window.__deleteSaved("__proto__")') is False and ph.ev('() => Object.keys(window.__WV.games).length') == 2)
    n = len(og); ok = ph.ev(f'() => window.__deleteSaved("{near}")'); time.sleep(0.5); og = sent(ph, 'ongoing')
    st = ph.ev(f'() => (g => [g in JSON.parse(localStorage.getItem("windvale.games")), JSON.parse(localStorage.getItem("near.gids") || "[]").includes(g), JSON.parse(localStorage.getItem("near.hosts") || "[]").includes(g)])("{near}")')
    check('app: __deleteSaved deletes a game hosted nearby, and its nearby marks', ok is True and ph.ev(f'() => !("{near}" in window.__WV.games)') and st == [False, False, False], (ok, st))
    check('app: and tells the new list once', len(og) == n + 1 and ids(og[-1]) == [local] and og[-1][1].get('canDelete') is True, og[n:])
    check('app: the home screen lists what is left', ph.page.locator('[data-act=gdel]').count() == 1)
    ph.ev(f'() => window.__openSaved("{local}")'); ph.page.wait_for_function('() => !window.__WV.ui.home'); ok = ph.ev(f'() => window.__deleteSaved("{local}")'); time.sleep(0.5)
    check('app: deleting the open game (one device) goes home first', ok is True and ph.ev('() => window.__WV.ui.home && !window.__WV.G && Object.keys(window.__WV.games).length === 0') and ph.page.locator('[data-act=gdel]').count() == 0 and ph.ev('() => localStorage.getItem("windvale.games")') == '{}')
    check('app: and the list is empty', ids(sent(ph, 'ongoing')[-1]) == [])
    # a nearby game open on the page, its log switched once (a version other than the first): home first, so it closes with that version
    ph.click('[data-act=hostnear]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home'); gid = ph.ev('() => window.__WV.G.gid'); ph.ev('() => window.__WV.goHome()')
    ph.ev(f'() => {{ window.__WV.games["{gid}"].ver = "000002"; window.__openSaved("{gid}"); }}'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home'); n = len(sent(ph))
    ok = ph.ev(f'() => window.__deleteSaved("{gid}")'); time.sleep(0.5); closes = [m[1] for m in sent(ph)[n:] if m[0] == 'nearby' and m[1].get('op') == 'close']
    st = ph.ev(f'() => (g => [g in JSON.parse(localStorage.getItem("windvale.games")), JSON.parse(localStorage.getItem("near.gids") || "[]").includes(g), JSON.parse(localStorage.getItem("near.hosts") || "[]").includes(g)])("{gid}")')
    check('app: deleting the open nearby game goes home, and it and its marks go', ok is True and ph.ev('() => window.__WV.ui.home && !window.__WV.G && Object.keys(window.__WV.games).length === 0') and st == [False, False, False], (ok, st))
    check('app: and it leaves the nearby game first, with its own version', len(closes) == 1 and closes[0].get('gid') == gid and closes[0].get('ver') == '000002', sent(ph)[n:])
    ph.click('[data-act=local]'); ph.page.wait_for_function('() => !window.__WV.ui.home'); ph.ev('() => window.__WV.goHome()'); ph.click('[data-act=gdel]'); ph.click('[data-act=confirmok]'); time.sleep(0.5)
    check('app: the ✕ in Your games deletes as before', ph.ev('() => Object.keys(window.__WV.games).length') == 0 and ids(sent(ph, 'ongoing')[-1]) == [])
    check('app: no console errors', not app_errors(ph), app_errors(ph)[:5]); ctx.close()
def t_app_appdelete(browser):
    ctx = app_ctx(browser); ph = app_phone(ctx); local, near = two_games(ph)
    ph.click('[data-act=local]'); ph.page.wait_for_function('() => !window.__WV.ui.home'); other = ph.ev('() => window.__WV.G.gid'); ph.ev('() => window.__WV.goHome()'); time.sleep(0.4); ph.page.close()
    q = app_phone(ctx, '?applist=1', 'applist', ready=False); time.sleep(1); before = json.loads(q.ev(DUMP)); did = q.ev('() => window.__did'); og = sent(q, 'ongoing')
    check('?applist=1 still writes nothing and connects to nothing', did['set'] == [] and not any(did[k] for k in ('ws', 'fetch', 'xhr', 'audio', 'gl', 'sw')), did)
    check('?applist=1 tells the list once, and that it can delete', len(og) == 1 and og[0][1].get('canDelete') is True and ids(og[0]) == sorted([local, near, other]) and len(sent(q)) == 1, sent(q)); q.page.close()
    keys = ('windvale.games', 'near.gids', 'near.hosts')
    for gid, kind, left in ((near, 'hosted nearby', [local, other]), (local, 'on one device', [other])):
        q = app_phone(ctx, '?appdelete=' + gid, 'appdelete', ready=False); time.sleep(1.5); after = json.loads(q.ev(DUMP)); did = q.ev('() => window.__did'); og = sent(q, 'ongoing')
        check(f'?appdelete deletes a game {kind} and tells the list once', len(og) == 1 and og[0][1].get('canDelete') is True and ids(og[0]) == sorted(left) and len(sent(q)) == 1, sent(q))
        want = dict(before); g = json.loads(want['windvale.games']); g.pop(gid); want['windvale.games'] = json.dumps(g, separators=(',', ':'), ensure_ascii=False)
        for k in ('near.gids', 'near.hosts'):
            if k in want: want[k] = json.dumps([x for x in json.loads(want[k]) if x != gid], separators=(',', ':'))
        check(f'?appdelete ({kind}): only that game goes, everything else stays as it was', after == want, {k: (before.get(k, '')[:200], after.get(k, '')[:200]) for k in set(before) | set(after) if before.get(k) != after.get(k)})
        check(f'?appdelete ({kind}): writes nothing else, no connection, sound, island, frames or service worker', set(did['set']) <= set(keys) and 'windvale.games' in did['set'] and not any(did[k] for k in ('ws', 'fetch', 'xhr', 'audio', 'gl', 'raf', 'sw', 'osc')), did)
        check(f'?appdelete ({kind}): the game itself never starts', q.ev('() => typeof window.__WV') == 'undefined' and q.ev('() => document.getElementById("app").innerHTML.trim()') == '')
        check(f'?appdelete ({kind}): no other errors', not app_errors(q), app_errors(q)[:5]); before = after; q.page.close()
    q = app_phone(ctx, '?appdelete=zzzzz', 'appdelete', ready=False); time.sleep(1.2); did = q.ev('() => window.__did'); og = sent(q, 'ongoing')
    check('?appdelete with an unknown code writes nothing and still tells the list once', did['set'] == [] and len(og) == 1 and ids(og[0]) == [other] and json.loads(q.ev(DUMP)) == before, (did, og)); q.page.close(); ctx.close()
    # The website has no app: ?appdelete does nothing there and the page runs as before
    ctx = app_ctx(browser, app=False); ph = app_phone(ctx, '', 'web'); ph.click('[data-act=local]'); ph.page.wait_for_function('() => !window.__WV.ui.home'); gid = ph.ev('() => window.__WV.G.gid'); ph.page.close()
    ph = app_phone(ctx, '?appdelete=' + gid, 'web')
    check('website: ?appdelete is ignored, the game opens as before', ph.ev(f'() => window.__WV.G && window.__WV.G.gid === "{gid}" && ("{gid}" in window.__WV.games)')); ctx.close()
def t_app_sound(browser):
    def start(audio):
        ctx = app_ctx(browser, audio); ph = app_phone(ctx, '', 'sound'); ph.page.mouse.click(30, 400); time.sleep(0.3); return ctx, ph
    did = lambda ph: ph.ev('() => window.__did')
    def tell(ph, audio): ph.ev('() => { window.__appAudio = %s; dispatchEvent(new Event("appaudio")); }' % json.dumps(audio)); time.sleep(0.2)
    def score(ph): n = did(ph)['osc']; ph.ev('() => window.__WV.SFX.score()'); return did(ph)['osc'] - n
    ctx, ph = start(None); check('sound, no app settings: effects play', score(ph) == 4 and did(ph)['audio'] == 1, did(ph)); ctx.close()
    ctx, ph = start({'fx': True, 'music': False}); check('sound, app music off: effects still play (Windvale has no music)', score(ph) == 4, did(ph)); ctx.close()
    ctx, ph = start({'fx': False, 'music': True}); d = did(ph)
    check('sound, app effects off: no tone and no audio context, even after a touch', score(ph) == 0 and ph.ev('() => (window.__WV.SFX.pick(), window.__WV.SFX.turn(), window.__did.osc)') == 0 and d['audio'] == 0, did(ph))
    check('sound: the own switch keeps its saved value', ph.ev('() => window.__WV.prefs.sfx') is True and ph.ev('() => JSON.parse(localStorage.getItem("windvale.prefs")).sfx') is not False)
    ph.click('[data-act=local]'); ph.page.wait_for_function('() => !window.__WV.ui.home'); dismiss(ph); ph.click('[data-act=menu]'); check('sound: the menu says the app has the effects off', ph.page.locator('#layer').inner_text().count('Off in Pocket Table’s settings') == 1)
    tell(ph, {'fx': True, 'music': True}); check('sound: app effects on again, effects play', score(ph) == 4, did(ph)); check('sound: and the menu no longer says it is off', 'Pocket Table' not in ph.page.locator('#layer').inner_text())
    time.sleep(1.2); h = did(ph)['hushed']; ph.ev('() => window.__WV.SFX.win()'); tell(ph, {'fx': False, 'music': True})
    check('sound: app effects off, the tones sounding stop at once', did(ph)['hushed'] - h == 6, did(ph)); check('sound: and no more start', score(ph) == 0)
    check('sound: no console errors', not app_errors(ph), app_errors(ph)[:5]); ctx.close()

def t_app_name(browser):
    """Pocket Table's one name for every game (LAYOUT.md section 6)."""
    names = lambda ph: [m[1]['name'] for m in sent(ph, 'name')]
    saved = lambda ph: ph.ev('() => JSON.parse(localStorage.getItem("windvale.name") || "null")')
    box = lambda ph: ph.page.input_value('#myname')
    gnames = lambda ph: ph.ev('() => Object.values(window.__WV.G.names)')
    def tell(ph, name): ph.ev('(n) => { window.__appPlayer = {name: n}; dispatchEvent(new Event("appplayer")); }', name); time.sleep(0.15)
    def local(ph): ph.click('[data-act=local]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home')
    ctx = app_ctx(browser, player={'name': 'Jeremy Long!'}, saved='Old'); ph = app_phone(ctx, '', 'name')
    check('name: the app’s name is the name here, cleaned and shortened as the box does, and saved', box(ph) == 'Jeremy L' and saved(ph) == 'Jeremy L', (box(ph), saved(ph)))
    check('name: and nothing is told back at start', names(ph) == [], names(ph))
    local(ph); gid = ph.ev('() => window.__WV.G.gid'); check('name: a new game uses it', 'Jeremy L' in gnames(ph), gnames(ph)); ph.ev('() => window.__WV.goHome()')
    tell(ph, 'Ana'); check('name: appplayer: the box and the saved name follow', box(ph) == 'Ana' and saved(ph) == 'Ana', (box(ph), saved(ph)))
    check('name: and the game already started keeps its names', 'Jeremy L' in ph.ev(f'() => Object.values(window.__WV.games["{gid}"].names)'), ph.ev(f'() => window.__WV.games["{gid}"].names'))
    check('name: and nothing is told back', names(ph) == [], names(ph))
    ph.page.fill('#myname', 'Bea!x'); tell(ph, 'Zed'); check('name: an app name is not taken while the player is typing in the box', box(ph) == 'Bea!x', box(ph))
    ph.ev('() => { const e = document.getElementById("name2"); if (e) e.value = "Cal"; }')        # the other player's name box (it may be folded away)
    local(ph); check('name: a name saved from the box tells the app once, cleaned', names(ph) == ['Beax'] and saved(ph) == 'Beax' and 'Beax' in gnames(ph), (names(ph), gnames(ph))); ph.ev('() => window.__WV.goHome()')
    ph.ev('() => { const e = document.getElementById("name2"); if (e) e.value = "Dov"; }')        # the other player's name box (it may be folded away)
    local(ph); check('name: the other player’s name on one device is not the app’s', names(ph) == ['Beax'] and ph.ev('() => JSON.parse(localStorage.getItem("windvale.name2"))') == 'Dov', names(ph)); ph.ev('() => window.__WV.goHome()')
    ph.ev('() => document.activeElement && document.activeElement.blur()'); tell(ph, 'Zed'); check('name: an app name is taken once the player is not typing', box(ph) == 'Zed' and saved(ph) == 'Zed' and names(ph) == ['Beax'], (box(ph), names(ph)))
    ph.click('[data-act=hostnear]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home')
    check('name: hosting uses the app’s name', ph.ev('() => window.__WV.G.names[window.__WV.G.mySeat]') == 'Zed', gnames(ph))
    check('name: no console errors', not app_errors(ph), app_errors(ph)[:5]); ctx.close()
    ctx = app_ctx(browser, player={'name': ''}, saved='Cyd'); ph = app_phone(ctx, '', 'name')
    check('name: the app has none: the saved name is told once at start', names(ph) == ['Cyd'] and box(ph) == 'Cyd', names(ph))
    for q in ('?applist=1', '?appdelete=zzzzz'):
        x = app_phone(ctx, q, 'name', ready=False); time.sleep(0.8); check(f'name: not in {q} loads', names(x) == [] and x.ev('() => window.__did.set') == [], (names(x), x.ev('() => window.__did.set'))); x.page.close()
    ctx.close()
    ctx = app_ctx(browser, player={'name': 'Eve'}, saved='Cyd'); ph = app_phone(ctx, '?applist=1', 'name', ready=False); time.sleep(0.8)
    check('name: ?applist=1 doesn’t take the app’s name either', saved(ph) == 'Cyd' and ph.ev('() => window.__did.set') == [], ph.ev('() => window.__did.set'))
    x = app_phone(ctx, '?appdelete=zzzzz', 'name', ready=False); time.sleep(0.8); check('name: nor does ?appdelete', saved(x) == 'Cyd' and x.ev('() => window.__did.set') == [], x.ev('() => window.__did.set')); ctx.close()
    ctx = app_ctx(browser, player={'name': ''}); ph = app_phone(ctx, '', 'name'); time.sleep(0.3); check('name: no name anywhere: nothing is told', names(ph) == [], names(ph)); ctx.close()
    ctx = app_ctx(browser, app=False, saved='Dee'); ph = app_phone(ctx, '', 'web'); check('website: the saved name shows as before', box(ph) == 'Dee')
    ph.page.fill('#myname', 'Fay'); local(ph); check('website: the name box works as before', 'Fay' in gnames(ph) and saved(ph) == 'Fay', gnames(ph)); ctx.close()

def t_report(browser):
    """Report a problem (games-ios docs/LAYOUT.md 7): from home, from the menu and on a table device, kept while offline, and in the app."""
    RELAY.reports.clear(); rng = random.Random(11)
    ph = Phone(new_ctx(browser), 'report'); J = ph.ev
    def sheet(): return ph.page.locator('#report-sheet')
    def say(p=None): return (p or ph).ev('() => document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent')
    def send(text, p=None):
        p = p or ph; p.page.locator('#report-sheet textarea').fill(text); p.page.locator('#report-sheet .go').click()
    def got(n, t=8):
        t0 = time.time()
        while time.time() - t0 < t and len(RELAY.reports) < n: time.sleep(0.1)
        return len(RELAY.reports) >= n
    def from_menu(p=None):
        p = p or ph; bar(p); p.click('[data-act=menu]'); p.click('.scrim [data-act=report]')
    def queue(): return json.loads(J("() => localStorage.getItem('report.queue.v1')") or '[]')
    ph.page.goto(URL); ph.page.wait_for_function(READY, timeout=15000)
    build = J('() => document.querySelector("meta[name=build]").content')
    ph.click('.homeinfo [data-act=report]'); check('report: the home screen opens the sheet', sheet().count() == 1 and ph.page.locator('#report-sheet h2').inner_text() == 'Report a problem')
    check('report: Send waits for words', ph.page.locator('#report-sheet .go').is_disabled())
    ph.page.locator('#report-sheet .no').click(); check('report: Cancel closes it', sheet().count() == 0)
    ph.click('.homeinfo [data-act=report]')
    ph.page.locator('#report-sheet input[type=file]').set_input_files(os.path.join(ROOT, 'icon-512.png'))
    ph.page.wait_for_function('() => { const i = document.querySelector("#report-sheet").shadowRoot.querySelector(".pic img"); return i && !i.hidden; }')
    ph.shot('report-home')
    send('The home screen looks odd'); ok = got(1)
    r = RELAY.reports[0] if ok else {}
    check('report: from home it reaches the relay', ok and r.get('game') == 'windvale' and r.get('where') == 'web' and r.get('text') == 'The home screen looks odd', {k: r.get(k) for k in ('game', 'where', 'text')})
    check('report: with the build, the screen and the picture', r.get('build') == build and r.get('device', {}).get('w') == PHONE['width'] and (r.get('shot') or '').startswith('data:image/jpeg') and len(r['shot']) < 600000, (r.get('build'), build, len(r.get('shot') or '')))
    check('report: at home the state says so', (r.get('state') or {}).get('home') is True and (r.get('state') or {}).get('game') is None and 'prefs' in (r.get('state') or {}), r.get('state'))
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=4000); check('report: the sheet closes after "Sent"', True)
    # in a game, from the menu: the menu closes first, the game goes with it
    ph.click('[data-act=local]'); ph.page.wait_for_function('() => window.__WV.G && !window.__WV.ui.home'); bar(ph)
    check('report: a first move', play_one(ph, rng))
    from_menu(); check('report: the menu closes, the sheet opens', sheet().count() == 1 and not J('() => window.__WV.ui.sheet'))
    ph.page.keyboard.press('Escape'); check('report: Escape closes it', sheet().count() == 0)
    # the seat and alert secrets of the game's record never go (it keeps them itself)
    J("() => { const G = window.__WV.G; G.alertIds = {A: 'aaaa1111', B: 'bbbb2222'}; G.nonce = 'n0n'; G.roster = {A: {nonce: 'r0s'}}; G.sentA = 'mine3333'; }")
    from_menu(); send('A move went wrong'); ok = got(2); r = RELAY.reports[1] if ok else {}
    g = (r.get('state') or {}).get('game') or {}; dump = json.dumps(r.get('state'))
    check('report: no seat or alert secrets in the state, at any depth', ok and all(k not in dump for k in ('alertIds', 'nonce', 'aaaa1111', 'n0n', 'r0s', 'mine3333')) and 'roster' in g, dump[:300])
    check('report: and the game keeps its own', J("() => { const G = window.__WV.G; return [G.alertIds.A, G.nonce, G.roster.A.nonce]; }") == ['aaaa1111', 'n0n', 'r0s'])
    check('report: from a game, its record goes with it', ok and g.get('gid') == J('() => window.__WV.G.gid') and len(g.get('moves', [])) == ph.moves() == 1 and (r.get('state') or {}).get('home') is False and g.get('names'), (g.get('gid'), len(g.get('moves', []))))
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=4000)
    # untick the game: only the words
    from_menu(); ph.page.locator('#report-sheet input.st').uncheck(); send('No game please'); ok = got(3)
    check('report: unticked, no game goes', ok and RELAY.reports[2].get('state') is None and RELAY.reports[2].get('text') == 'No game please')
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=4000)
    no_errors('report', ph)
    # an error on the page is in the next report
    J('() => setTimeout(() => { throw new Error("boom in a test"); })'); time.sleep(0.3)
    from_menu(); send('After an error'); ok = got(4)
    check('report: recent errors go with it', ok and any('boom in a test' in e for e in RELAY.reports[3].get('errors', [])), RELAY.reports[3].get('errors') if ok else None)
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=4000)
    # keys typed into the sheet never reach the game: a tile is picked (R turns it, Enter places it) while the sheet is up
    bar(ph); J('() => { const V = window.__WV, L = V.placementsNow().list, c = L.find(c => L.filter(d => d.x === c.x && d.y === c.y).length > 1) || L[0]; V.pickCell(c.x, c.y, null, -1); }')
    snap = '() => { const V = window.__WV, p = V.ui.pick; return [V.G.moves.length, p && [p.stage, p.x, p.y, p.r, p.f], V.ui.prefR, V.ui.sheet]; }'
    before = J(snap)
    check('report: a tile is picked to try the keys on', before[1] is not None and before[1][0] == 'tile', before)
    from_menu(); ph.page.locator('#report-sheet textarea').click()
    for k in ['t', 'a', 'k', 'e', 'Space', 'r', 'Shift+R', 'Enter', '1', 'Backspace', 'ArrowLeft', 'u']: ph.page.keyboard.press(k)
    typed = ph.page.locator('#report-sheet textarea').input_value()
    check('report: typing in the sheet stays in the sheet', typed == 'take rRu\n', repr(typed))
    check('report: and the game is as it was', J(snap) == before, (before, J(snap)))
    ph.page.mouse.click(195, 830)          # the dimmed part: the box loses the cursor, the sheet stays
    check('report: a touch on the dimmed part keeps the sheet and what was typed', sheet().count() == 1 and ph.page.locator('#report-sheet textarea').input_value() == typed and J('() => document.activeElement === document.body'), J('() => document.activeElement && document.activeElement.tagName'))
    for k in ['r', 'Shift+R', 'Enter', 'Space']: ph.page.keyboard.press(k)
    check('report: keys with the box not focused still never reach the game', J(snap) == before, (before, J(snap)))
    ph.page.keyboard.press('Escape'); time.sleep(0.2)
    check('report: Escape closes it, the tile still picked', sheet().count() == 0 and J(snap) == before, J(snap))
    if J('() => window.__WV.ui.pick.rots.length') > 1:
        ph.page.keyboard.press('r'); check('report: and the game takes its keys again (R turns the tile)', J(snap) != before, J(snap))
    # an older relay (no /report yet) refuses it: kept, never "Sent"; one that says it isn't a report: refused, dropped
    RELAY.report_status = 404
    from_menu(); send('An old relay')
    ph.page.wait_for_function('() => /Kept on this device/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', timeout=8000)
    check('report: a relay without /report: kept, not "Sent"', len(queue()) == 1 and 'Sent' not in say())
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=5000)
    RELAY.report_status = 400
    from_menu(); send('Not a report')
    ph.page.wait_for_function('() => /refused/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', timeout=8000)
    check('report: refused as not a report: dropped, says so', J("() => localStorage.getItem('report.queue.v1')") is None and len(RELAY.reports) == 4)
    RELAY.report_status = 0
    ph.page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=5000)
    # no internet: kept on the device, sent on the next load once it's back
    RELAY.go_down()
    from_menu(); send('Sent while offline')
    ph.page.wait_for_function('() => /Kept on this device/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', timeout=8000)
    check('report: offline, it is kept', len(RELAY.reports) == 4 and len(queue()) == 1)
    RELAY.come_up(); ph.page.reload(); ph.page.wait_for_function(READY, timeout=15000); ok = got(5, 12)
    check('report: back online, it goes by itself', ok and RELAY.reports[4].get('text') == 'Sent while offline' and J("() => localStorage.getItem('report.queue.v1')") is None)
    ph.ctx.close()
    # a table device: its menu has it too, and the report says it is the table
    A = Phone(new_ctx(browser), 'reportA'); T = Phone(new_ctx(browser), 'reportT')
    code = host_online(A, 'Ana'); table_join(T, code); bar(T)
    from_menu(T); check('report: the table device’s menu opens the sheet', T.page.locator('#report-sheet').count() == 1 and not T.ev('() => window.__WV.ui.sheet'))
    send('From the table', T); ok = got(6)
    st = (RELAY.reports[5].get('state') or {}) if ok else {}
    check('report: from the table, with its game', ok and (st.get('game') or {}).get('table') is True and (st.get('game') or {}).get('gid') == code, st.get('game'))
    check('report: from the table, no seat or alert secrets', ok and all(k not in json.dumps(st) for k in ('nonce', 'alertIds', 'alertId', 'alertTopic')), json.dumps(st)[:300])
    no_errors('reporttable', A, T); A.ctx.close(); T.ctx.close()
    # in the app: the app takes the picture and sends it (op snap, then op report)
    ctx = app_ctx(browser); P = app_phone(ctx, '', 'appreport'); P.click('.homeinfo [data-act=report]')
    P.page.wait_for_function('() => window.__sent.some(m => m[1].op === "snap")', timeout=3000)
    P.ev('() => window.__reportSnapped("data:image/jpeg;base64,/9j/4AAQ")')
    P.page.wait_for_selector('#report-sheet input.sh', timeout=3000)
    check('report: in the app there is no file box, a picture box instead', P.page.locator('#report-sheet input[type=file]').count() == 0)
    P.page.locator('#report-sheet textarea').fill('From the app'); P.page.locator('#report-sheet .go').click()
    P.page.wait_for_function('() => window.__sent.some(m => m[1].op === "report")', timeout=3000)
    m = [x[1] for x in sent(P, 'report')][0]
    check('report: the app is handed it, picture asked for', m['report']['game'] == 'windvale' and m['report']['text'] == 'From the app' and m['shot'] is True and m['report']['where'] == 'app', m)
    check('report: nothing went to the relay from the page', len(RELAY.reports) == 6)
    P.ev('() => window.__reportDone({sent: true})'); P.page.wait_for_function('() => /Sent/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', timeout=3000)
    check('report: the app says sent: the sheet says so', True)
    check('appreport: no console errors', not app_errors(P), app_errors(P)[:5]); ctx.close()

TESTS = [('report', lambda pw, b: t_report(b)), ('onephone', lambda pw, b: t_onephone(b)), ('online', lambda pw, b: t_online(b)), ('resume', lambda pw, b: t_resume(b)),
         ('upgrade', lambda pw, b: t_upgrade(b)), ('alerts', lambda pw, b: t_alerts(b)), ('relay', lambda pw, b: t_relay(b)), ('seat', lambda pw, b: t_seat(b)), ('reopen', lambda pw, b: t_reopen(pw)),
         ('offline', lambda pw, b: t_offline(b)), ('multi', lambda pw, b: t_multi(b)), ('options', lambda pw, b: t_options(b)),
         ('table', lambda pw, b: t_table(b)), ('seats', lambda pw, b: t_seats(b)), ('calm', lambda pw, b: t_calm(b)),
         ('app_delete', lambda pw, b: t_app_delete(b)), ('app_appdelete', lambda pw, b: t_app_appdelete(b)), ('app_sound', lambda pw, b: t_app_sound(b)), ('app_name', lambda pw, b: t_app_name(b)), ('sound', lambda pw, b: t_sound(pw) or t_sound(pw, 'GGWAVE_PROTOCOL_AUDIBLE_FAST'))]
with sync_playwright() as pw:
    browser = pw.webkit.launch(headless=True) if WEBKIT else pw.chromium.launch(channel='chrome', headless=True, args=GPU)
    for name, fn in TESTS:
        if ONLY and name not in ONLY.split(','): continue
        if WEBKIT and name in ('sound', 'offline'): continue
        print('==', name, flush=True); t0 = time.time()
        try: fn(pw, browser)
        except Exception as e:
            import traceback; traceback.print_exc(); check(name + ': ran without exceptions', False, str(e)[:400])
        print('   (%.0fs)' % (time.time() - t0), flush=True)
    browser.close()
fails = [r for r in results if not r[1]]
print('\n%d checks, %d failed' % (len(results), len(fails)))
for f in fails: print('  FAIL', f[0], f[2] if f[2] else '')
sys.exit(1 if fails else 0)
