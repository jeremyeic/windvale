#!/usr/bin/env python3
"""Live check against the published site and the real game relay (https://game-relay.jeremyeichhorn.workers.dev, no mocks).
Two separate browser profiles play each other online for a few turns (with a take-back), compare game-check codes, see
each other's presence, then a third, empty profile resumes the game by its code and makes a move that reaches the host.
Run: <venv>/bin/python tests/live.py [URL]   (default: the GitHub Pages site). About 20 relay messages (no daily limit)."""
import json, random, sys, time, urllib.request
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else 'https://jeremyeic.github.io/windvale/'
GPU = ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
PHONE = {'width': 390, 'height': 844}
SEEN = "try{ if(!localStorage.getItem('windvale.prefs')) localStorage.setItem('windvale.prefs', JSON.stringify({seen:{primer:1}})); }catch(e){}"
ok_all = True

def check(name, cond, detail=''):
    global ok_all
    ok_all &= bool(cond); print(('PASS ' if cond else 'FAIL ') + name + ('' if cond or not detail else ' :: ' + str(detail)), flush=True)

class Phone:
    def __init__(self, browser, name):
        self.ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, service_workers='block'); self.ctx.add_init_script(SEEN)
        self.page = self.ctx.new_page(); self.name = name; self.errors = []
        self.page.on('console', lambda m: m.type == 'error' and 'WebGL' not in m.text and 'GPU stall' not in m.text and self.errors.append(m.text))
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
    def ev(self, js, arg=None): return self.page.evaluate(js, arg) if arg is not None else self.page.evaluate(js)
    def click(self, sel): self.page.locator(sel).first.click(timeout=8000)
    def moves(self): return self.ev('() => window.__WV.G ? window.__WV.G.moves.length : -1')
    def hash(self): return self.ev('() => window.__WV.S ? window.__WV.P.stateHash(window.__WV.S) : null')

def bar(ph):
    for _ in range(4):
        for sel in ['.gate [data-act=gateok]', '.toast [data-act=toastok]', '[data-act=recapok]', '.scrim [data-act=close]']:
            loc = ph.page.locator(sel)
            if loc.count() and loc.first.is_visible():
                try: loc.first.click(timeout=1500)
                except Exception: pass
        time.sleep(0.15)

def wait_moves(ph, n, t=25):
    t0 = time.time()
    while time.time() - t0 < t:
        if ph.moves() >= n: return True
        time.sleep(0.1)
    return False

def play(ph, rng):
    r = [rng.random() for _ in range(3)]
    a = ph.ev("""([r1,r2,r3]) => { const V=window.__WV; if (!V.canAct()) return null; const L=V.placementsNow().list; const c=L[Math.floor(r1*L.length)];
      const o=V.E.meepleOptions(V.S,c.x,c.y,c.r); return {x:c.x, y:c.y, r:c.r, f:(o.length && r2<.5) ? o[Math.floor(r3*o.length)] : -1}; }""", r)
    if not a: return False
    bar(ph); m0 = ph.moves()
    ph.ev('(a) => window.__WV.pickCell(a.x, a.y, a.r, -1)', a); ph.click('[data-act=placego]')
    if ph.ev('() => !!(window.__WV.ui.pick && window.__WV.ui.pick.stage === "wanderer")'):
        ph.click('[data-act=optpick][data-f="%d"]' % a['f']); ph.click('[data-act=commit]')
    return wait_moves(ph, m0 + 1, 6)

with sync_playwright() as pw:
    b = pw.chromium.launch(channel='chrome', headless=True, args=GPU); rng = random.Random(int(time.time()))
    A = Phone(b, 'A'); B = Phone(b, 'B')
    A.page.goto(URL); A.page.fill('#myname', 'Ana'); A.click('[data-act=hostnet]'); bar(A)
    code = A.ev('() => window.__WV.G.gid'); print('game code', code, 'build', A.ev('() => document.querySelector("meta[name=build]").content'))
    A.page.wait_for_function('() => window.__WV.NET.status === "online"', timeout=20000)
    B.page.goto(URL); B.page.fill('#myname', 'Ben'); B.click('[data-act=joinnet]'); B.page.fill('#jcode', code); B.click('[data-act=joingo]')
    t0 = time.time(); B.page.wait_for_function('() => window.__WV.G && window.__WV.G.mySeat', timeout=30000)
    check('guest joined through the real relay in %.1fs' % (time.time() - t0), B.ev('() => window.__WV.G.mySeat') == 'B')
    A.page.wait_for_function('() => window.__WV.G.joined', timeout=20000); check('host sees the guest', A.ev('() => window.__WV.G.names.B') == 'Ben')
    base = A.ev('() => window.__WV.NET.BASE'); check('the page uses the game relay', 'game-relay.' in base, base)
    try: A.page.wait_for_function('() => window.__WV.NET.here("B")', timeout=30000); seen = True
    except Exception: seen = False
    check('host sees the guest looking at the game (presence)', seen)
    lat = []
    for i in range(8):
        me, other = (A, B) if A.ev('() => window.__WV.E.actor(window.__WV.S)') == 'A' else (B, A)
        if i == 5:
            n0 = A.moves(); last = A.ev('() => window.__WV.S.by'); who = A if last == 'A' else B; oth = B if who is A else A
            bar(who); who.click('[data-act=undo]'); who.click('[data-act=undook]'); okm = wait_moves(oth, n0 + 1); time.sleep(0.4)
            check('take-back reaches the other phone', okm and A.hash() == B.hash()); continue
        n0 = me.moves(); t1 = time.time()
        if not play(me, rng): check('move %d registered' % i, False); break
        got = wait_moves(other, n0 + 1); lat.append(time.time() - t1)
        if not got: check('move %d reached the other phone' % i, False); break
    time.sleep(0.5)
    check('both phones in step after 8 turns (hash %s, move %d)' % (A.hash(), A.moves()), A.hash() == B.hash() and A.moves() == B.moves(), (A.hash(), B.hash()))
    if lat: print('move delivery: median %.2fs, max %.2fs' % (sorted(lat)[len(lat) // 2], max(lat)))
    topic = A.ev('() => window.__WV.NET.topicOf(window.__WV.G.gid)')
    rq = urllib.request.Request(base + '/' + topic + '/json?since=all', headers={'User-Agent': 'windvale-live-check'})
    stored = [json.loads(l) for l in urllib.request.urlopen(rq, timeout=20).read().decode().splitlines() if l.strip()]
    check('the relay holds the game (%d messages)' % len(stored), len(stored) >= 8 and all('message' in m and 'time' in m for m in stored))
    B.ctx.close()
    C = Phone(b, 'C'); C.page.goto(URL); C.page.fill('#myname', 'Ben'); C.click('[data-act=joinnet]'); C.page.fill('#jcode', code); C.click('[data-act=joingo]')
    try: C.page.wait_for_selector('[data-act=resumeas][data-s=B]', timeout=30000); asked = True
    except Exception: asked = False
    check('fresh profile resuming by code is asked which player it is', asked)
    if asked:
        C.click('[data-act=resumeas][data-s=B]'); time.sleep(1)
        check('resumed game matches the host', C.hash() == A.hash() and C.moves() == A.moves(), (C.moves(), A.moves()))
        if C.ev('() => window.__WV.canAct()'):
            n0 = C.moves(); play(C, rng); check('move from the resumed profile reaches the host', wait_moves(A, n0 + 1) and A.hash() == C.hash())
        else:
            n0 = A.moves(); play(A, rng); check('host move reaches the resumed profile', wait_moves(C, n0 + 1) and A.hash() == C.hash())
    errs = A.errors + C.errors; check('no console errors', not errs, errs[:3])
    b.close()
print('LIVE OK' if ok_all else 'LIVE FAILURES'); sys.exit(0 if ok_all else 1)
