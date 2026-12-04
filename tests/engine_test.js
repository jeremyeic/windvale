// Engine tests: run by tests/run_engine.py with macOS jsc (ENGINE + GEO + PROTO sections are prepended).
var fails = 0, checks = 0;
function ok(c, msg){ checks++; if (!c){ fails++; print('FAIL: ' + msg); } }
function eq(a, b, msg){ ok(JSON.stringify(a) === JSON.stringify(b), msg + ' expected ' + JSON.stringify(b) + ' got ' + JSON.stringify(a)); }

// 1. tile set
eq(E.TOTAL, 72, 'tile count');
E.TYPES.forEach(function(T){
  var seen = {}; T.F.forEach(function(f){ f.ports.forEach(function(p){ ok(!seen[p], T.n + ' port ' + p + ' used twice'); seen[p] = 1; }); });
  for (var p = 0; p < 12; p++) ok(seen[p], T.n + ' port ' + p + ' unassigned');
  // side letters agree with ports
  for (var s = 0; s < 4; s++){ var mid = T.F[T.portF[3 * s + 1]]; var want = {c:'c', r:'r', f:'f'}[T.sides[s]]; ok(mid && mid.k === want, T.n + ' side ' + s + ' kind'); }
  // meadow definitions agree with the drawn geometry (flood fill)
  var g = GEO.build(T.id);
  var fieldFeats = T.F.map(function(f, i){ return f.k === 'f' ? i : -1; }).filter(function(i){ return i >= 0; });
  var compsWithPorts = g.compPorts.filter(function(ps){ return ps.size; });
  eq(compsWithPorts.length, fieldFeats.length, T.n + ' meadow pieces');
  fieldFeats.forEach(function(fi){
    var f = T.F[fi]; var match = g.compPorts.filter(function(ps){ return ps.size && f.ports.every(function(p){ return ps.has(p); }) && ps.size === f.ports.length; });
    ok(match.length === 1, T.n + ' meadow ' + fi + ' ports ' + JSON.stringify(f.ports) + ' vs ' + JSON.stringify(g.compPorts.map(function(s){ return Array.from(s); })));
  });
  // every port's drawn class matches its feature kind
  for (var q = 0; q < 12; q++){ var pt = GEO.portPoint(q, 0.03), a = GEO.at(T.id, pt[0], pt[1]), f2 = T.F[T.portF[q]];
    ok(a.k === f2.k || (f2.k === 'r' && a.k === 'r'), T.n + ' port ' + q + ' drawn as ' + a.k + ' but is ' + f2.k); }
  // anchors lie on their own feature
  g.anchors.forEach(function(an, fi){ var f = T.F[fi]; var a = GEO.at(T.id, an[0], an[1]);
    var good = f.k === 's' ? true : (a.k === f.k && (f.k === 'r' || a.f === fi || f.k === 'c'));
    ok(good, T.n + ' anchor ' + fi + ' (' + f.k + ') at ' + an.map(function(x){ return x.toFixed(2); }) + ' is ' + a.k + a.f); });
  // villages adjacent to meadows: the meadow touches the village in the drawing
  T.F.forEach(function(f, fi){ if (f.k !== 'f') return; var N = GEO.N, touch = {};
    for (var c = 0; c < N * N; c++){ if (g.kind[c] !== 0 || g.feat[c] !== fi) continue; var i = c % N, j = (c - i) / N;
      [[1,0],[-1,0],[0,1],[0,-1],[2,0],[-2,0],[0,2],[0,-2]].forEach(function(d){ var a2 = i + d[0], b2 = j + d[1]; if (a2 < 0 || b2 < 0 || a2 >= N || b2 >= N) return; var e = b2 * N + a2; if (g.kind[e] === 2) touch[g.feat[e]] = 1; }); }
    eq(Object.keys(touch).map(Number).sort(), f.adj.slice().sort(), T.n + ' meadow ' + fi + ' borders villages');
  });
});

// 2. rotation + matching
ok(E.MATCH(0) === 8 && E.MATCH(4) === 10 && E.MATCH(7) === 1 && E.MATCH(9) === 5, 'port matching');
var S0 = E.newGame({gid:'abcde'});
eq(S0.deck.length + 1 + 1, 72, 'deck + start + current');
var S0b = E.newGame({gid:'abcde'});
eq(S0b.deck, S0.deck, 'deterministic deck');

// 3. hand-built scoring: two village edges facing each other make a finished 2-tile village
function mk(tiles){ return {placed:tiles.map(function(t){ return {x:t[0], y:t[1], t:t[2], r:t[3], m:t[4] || null}; })}; }
var A1 = E.analyze(mk([[0,0,4,0],[0,-1,4,2]]));
var vg = A1.G.get(A1.gOf(0, 0)); ok(vg.done && vg.tiles.size === 2, 'two village edges close a village');
eq(E.value(vg, false), 4, 'small village worth 4');
var A2 = E.analyze(mk([[0,0,20,0],[0,-1,20,0],[0,1,20,0]]));
var rg = A2.G.get(A2.gOf(0, 0)); ok(!rg.done && rg.open === 2 && rg.tiles.size === 3, 'open straight path');
var sh = E.analyze(mk([[0,0,1,0],[-1,-1,20,0],[0,-1,20,0],[1,-1,20,0],[-1,0,20,0],[1,0,20,0],[-1,1,20,0],[0,1,20,0],[1,1,20,0]]));
var sg = sh.G.get(sh.gOf(0, E.TYPES[1].shrine)); ok(sg.done && sg.ns === 8, 'surrounded shrine is finished');

// 4. full random games: legality, scoring sanity, take-back, encode/decode
var seed = 7; function R(){ seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; }
var games = 0, totalMoves = 0, discards = 0;
for (var gN = 0; gN < 60; gN++){
  var gid = ''; for (var k = 0; k < 5; k++) gid += Math.floor(R() * 36).toString(36);
  var G = {gid:gid, moves:[]}, st = [P.fresh(G)], S = st[0], guard = 0;
  while (S.phase === 'play' && guard++ < 200){
    if (R() < 0.08 && st.length > 1){ G.moves.push('u'); st = P.step(st, 'u'); S = st[st.length - 1]; continue; }
    var pl = E.placements(S); ok(pl.length > 0, 'a drawn tile always has a spot');
    var c = pl[Math.floor(R() * pl.length)];
    var opts = E.meepleOptions(S, c.x, c.y, c.r);
    var f = (opts.length && R() < 0.55) ? opts[Math.floor(R() * opts.length)] : -1;
    var a = {t:'place', x:c.x, y:c.y, r:c.r, f:f};
    var code = P.encode(a); eq(P.decode(code), a, 'encode/decode');
    ok(code.length === 7, 'move code length');
    ok(('M' + gid + '00' + code + 'x').length <= 16, 'message length');
    G.moves.push(code); st = P.step(st, code); S = st[st.length - 1];
    ok(S.left.A >= 0 && S.left.B >= 0 && S.left.A <= 7 && S.left.B <= 7, 'wanderer supply in range');
    // wanderers on board + supply = 7
    ['A','B'].forEach(function(s){ var on = S.placed.filter(function(p){ return p.m && p.m.s === s; }).length; ok(on + S.left[s] === 7, 'wanderers conserved ' + s); });
  }
  ok(S.phase === 'over', 'game ends');
  eq(S.placed.length + S.disc.length, 72, 'every tile placed or set aside');
  discards += S.disc.length;
  var sumA = S.pts.A.c + S.pts.A.r + S.pts.A.s + S.fin.A.c + S.fin.A.r + S.fin.A.s + S.fin.A.f;
  ok(sumA === S.score.A, 'score breakdown adds up');
  // replay determinism + snapshot round trip
  var st2 = P.replay(G), S2 = st2[st2.length - 1];
  ok(P.stateHash(S2) === P.stateHash(S), 'replay matches');
  var snap = P.msgS({gid:gid, role:'host', hostSeat:'B', names:{A:'Ana', B:'Ben'}, moves:G.moves});
  var ps = P.parse(snap); ok(ps && ps.type === 'S' && ps.moves.length === G.moves.length && ps.hostSeat === 'B' && ps.names.A === 'Ana', 'snapshot parse');
  games++; totalMoves += G.moves.length;
}
// 5. message parsing
var Gm = {gid:'k3x9q', hostSeat:'A', names:{A:'Ana', B:'Ben'}, moves:['p' + 'i0' + 'hz' + '2' + '3', 'u']};
ok(P.parse(P.msgN(Gm)).name === 'Ana', 'N parse');
ok(P.parse(P.msgJ(Gm)).name === 'Ben', 'J parse');
var m0 = P.parse(P.msgM(Gm, 0, 'a')); ok(m0 && m0.code === Gm.moves[0] && m0.i === 0 && m0.chk === 'a', 'M parse');
var m1 = P.parse(P.msgM(Gm, 1, 'b')); ok(m1 && m1.code === 'u', 'M undo parse');
ok(P.parse('Mk3x9q00zzzzzzzz') === null, 'bad move rejected');
ok(P.parse(P.msgR(Gm)).n === 2, 'R parse');
ok(P.parse(P.msgA(Gm, 'B', 'abcd1234')).id === 'abcd1234', 'A parse');
// 6. three to five players: seats, turn order, conservation, scoring, ties, messages
var S2p = E.newGame({gid:'abcde'});
ok(!('seats' in S2p) && Object.keys(S2p.score).join() === 'A,B' && Object.keys(S2p.left).join() === 'A,B', 'a two-player game keeps its old shape');
var many = 0;
for (var n = 3; n <= 5; n++) for (var gM = 0; gM < 12; gM++){
  var gid2 = ''; for (var k2 = 0; k2 < 5; k2++) gid2 += Math.floor(R() * 36).toString(36);
  var Gn = {gid:gid2, n:n, moves:[]}, stn = [P.fresh(Gn)], Sn = stn[0], L = E.SEATS.slice(0, n), guard2 = 0, order = [];
  eq(Sn.seats, L, n + ' players: seats');
  eq(Sn.deck, E.newGame({gid:gid2}).deck, n + ' players: same deck as two players');
  while (Sn.phase === 'play' && guard2++ < 200){
    if (R() < 0.06 && stn.length > 1){ Gn.moves.push('u'); stn = P.step(stn, 'u'); Sn = stn[stn.length - 1]; order.pop(); continue; }
    order.push(Sn.cur);
    var pl2 = E.placements(Sn), c2 = pl2[Math.floor(R() * pl2.length)], o2 = E.meepleOptions(Sn, c2.x, c2.y, c2.r);
    var code2 = P.encode({t:'place', x:c2.x, y:c2.y, r:c2.r, f:(o2.length && R() < 0.6) ? o2[Math.floor(R() * o2.length)] : -1});
    Gn.moves.push(code2); stn = P.step(stn, code2); Sn = stn[stn.length - 1];
    L.forEach(function(s){ var on = Sn.placed.filter(function(p){ return p.m && p.m.s === s; }).length; ok(on + Sn.left[s] === 7 && Sn.left[s] >= 0, n + ' players: wanderers conserved ' + s); });
  }
  ok(Sn.phase === 'over', n + ' players: game ends');
  ok(order.every(function(s, i){ return s === L[i % n]; }), n + ' players: turns go round in seat order');
  L.forEach(function(s){ var p = Sn.pts[s], f = Sn.fin[s]; ok(p.c + p.r + p.s + f.c + f.r + f.s + f.f === Sn.score[s], n + ' players: breakdown adds up ' + s); });
  var top = Math.max.apply(null, L.map(function(s){ return Sn.score[s]; })), tied = L.filter(function(s){ return Sn.score[s] === top; });
  ok(Sn.winner.draw ? (tied.length > 1 && Sn.winner.tied.join() === tied.join()) : (tied.length === 1 && Sn.winner.who === tied[0]), n + ' players: winner');
  var r2 = P.replay(Gn); ok(P.stateHash(r2[r2.length - 1]) === P.stateHash(Sn), n + ' players: replay matches');
  var names = {}; L.forEach(function(s, i){ names[s] = 'P' + s; });
  var snap2 = P.parse(P.msgS({gid:gid2, n:n, role:'host', hostSeat:L[n - 1], names:names, moves:Gn.moves}));
  ok(snap2 && snap2.n === n && snap2.hostSeat === L[n - 1] && snap2.names[L[n - 1]] === 'P' + L[n - 1] && snap2.moves.length === Gn.moves.length, n + ' players: snapshot round trip');
  many++;
}
// shared features: the most wanderers wins, ties pay everyone tied
eq(E.winners({mee:{A:1, B:2, C:2, D:0, E:1}}), ['B', 'C'], 'tie between two of five');
eq(E.winners({mee:{A:0, B:0, C:0, D:0, E:3}}), ['E'], 'fifth seat wins a feature');
var Gq = {gid:'k3x9q', n:4, hostSeat:'A', names:{A:'Ana', B:'Ben', C:'Cy', D:'Dee'}, nonce:'x7q', joinName:'Dee', moves:[]};
var pn = P.parse(P.msgN(Gq)); ok(pn && pn.n === 4 && pn.hostSeat === 'A', 'N carries the player count');
ok(P.parse(P.msgN({gid:'k3x9q', hostSeat:'B', names:{B:'Ben'}})).n === 2, 'two-player N unchanged');
var ph = P.parse(P.msgH(Gq)); ok(ph && ph.type === 'H' && ph.nonce === 'x7q' && ph.name === 'Dee' && P.msgH(Gq).length <= 16, 'H parse');
var pk = P.parse(P.msgK(Gq, 'C', 'x7q', 'Dee')); ok(pk && pk.seat === 'C' && pk.nonce === 'x7q' && pk.name === 'Dee', 'K parse');
ok(P.parse(P.msgK(Gq, '-', 'x7q', '')).seat === null, 'K full');
ok(P.parse(P.msgA(Gq, 'E', 'abcd1234')).seat === 'E' && P.parse(P.msgX(Gq, 'D')).seat === 'D', 'A and X take seats C-E');
print('3-5 player games ' + many);
print('games ' + games + ', moves ' + totalMoves + ', set aside ' + discards + ', checks ' + checks);
if (!fails) print('ENGINE TESTS PASSED'); else print(fails + ' FAILURES');
