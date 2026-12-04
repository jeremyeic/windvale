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
  for (var s = 0; s < 4; s++){ var mid = T.F[T.portF[3 * s + 1]]; var want = {c:'c', r:'r', f:'f', b:'b'}[T.sides[s]]; ok(mid && mid.k === want, T.n + ' side ' + s + ' kind'); }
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
// 7. expansions: The Brook (1), The Hermit (2), Taverns and Great Halls (4), Market and Mason (8)
eq([0, 1, 2, 4, 8, 15].map(function(x){ return E.total(x); }), [72, 83, 79, 84, 86, 116], 'tiles in a game with each expansion');
eq(E.TYPES.slice(0, E.BASEN).every(function(T){ return !T.x; }) && E.TYPES.slice(E.BASEN).every(function(T){ return T.x; }), true, 'original kinds keep ids 0-23');
var B0 = E.newGame({gid:'abcde'}), B0x = E.newGame({gid:'abcde', x:0});
eq(JSON.stringify(B0x), JSON.stringify(B0), 'x=0 is exactly the original game');
ok(!('x' in B0) && !('figs' in B0) && !('goods' in B0) && !('bk' in B0) && !('bt' in B0), 'an original game has no expansion state');
eq(Object.keys(B0.pts.A).join(), 'c,r,s,f', 'original score breakdown keys');
var X15 = E.newGame({gid:'abcde', x:15});
eq(X15.placed[0].t, E.SPRING, 'the brook starts at its spring');
eq(X15.deck.length + 2, 116, 'deck + spring + current with everything on');
eq(JSON.stringify(E.newGame({gid:'abcde', x:15})), JSON.stringify(X15), 'deterministic deck with expansions');
eq(X15.figs.A, {T:1, M:1, G:1, H:1}, 'special figures with everything on');
eq(Object.keys(X15.pts.A).join(), 'c,r,s,f,g,m', 'breakdown keys with everything on');
ok(E.TYPES[X15.tile].x === 1 && X15.deck.slice(-8).every(function(t){ return E.TYPES[t].x === 1 && !E.TYPES[t].end; }) && X15.deck[X15.deck.length - 9] === E.POND, 'brook tiles first, mill pond last of them');
eq(E.placements(X15).every(function(p){ return p.x === 0 && p.y === 1; }), true, 'a brook tile only goes at the open end');
// no doubling back: after a bend one way, the next bend must turn the other way
(function(){
  var bend = E.TYPES.findIndex(function(T){ return T.n === 'Brook bend'; }), str = E.TYPES.findIndex(function(T){ return T.n === 'Straight brook'; });
  var S = E.newGame({gid:'abcde', x:1}); S.tile = bend;
  var opts = E.placements(S); eq(opts.length, 2, 'a bend can turn either way at first');
  // brook flows south into (0,1); r=1 makes the bend's sides E,S... find the one turning to the east (left)
  var east = opts.filter(function(p){ return E.brookTurn(E.TYPES[bend], p.r, S.bk).ex === 1; })[0];
  var S1 = E.apply(S, {t:'place', x:0, y:1, r:east.r, f:-1});
  eq(S1.bk, {x:1, y:1, h:1, lt:-1}, 'the brook turns east');
  S1.tile = bend; var o2 = E.placements(S1); eq(o2.length, 1, 'only the other turn is allowed next');
  eq(E.brookTurn(E.TYPES[bend], o2[0].r, S1.bk).ex, 2, 'the next bend turns back south');
  var bad = [0,1,2,3].filter(function(r){ var q = E.brookTurn(E.TYPES[bend], r, S1.bk); return q && q.ex === 0; })[0];
  ok(/brook/.test(E.why(S1, {t:'place', x:1, y:1, r:bad, f:-1})), 'turning the same way again is refused');
  S1.tile = str; var o3 = E.placements(S1); eq(o3.length, 1, 'a straight piece carries on');
  var S2 = E.apply(S1, {t:'place', x:1, y:1, r:o3[0].r, f:-1}); eq(S2.bk, {x:2, y:1, h:1, lt:-1}, 'a straight piece keeps the last bend');
  S2.tile = E.POND; var S3 = E.apply(S2, {t:'place', x:2, y:1, r:E.placements(S2)[0].r, f:-1}); eq(S3.bk, null, 'the mill pond ends the brook');
  S3.tile = E.START; ok(E.placements(S3).length > 3, 'after the brook, tiles go anywhere');
})();
// figure rules
(function(){
  var T3 = E.TYPES.findIndex(function(T){ return T.n === 'Village gate and road'; });
  var S = E.newGame({gid:'q1w2e', x:15 & ~1}); S.tile = T3;   // no brook: start tile is the gate
  // the village gate tile below the start: village 0 faces north? use placements to find a fit
  var pl = E.placements(S), c = pl[0];
  var Sb = E.newGame({gid:'q1w2e', x:2}); Sb.tile = T3; var pb = E.placements(Sb)[0];
  ok(/isn’t in this game/.test(E.why(Sb, {t:'place', x:pb.x, y:pb.y, r:pb.r, f:0, k:'T'})), 'a tall wanderer needs Taverns and Great Halls');
  var meadow = E.TYPES[T3].F.findIndex(function(f){ return f.k === 'f'; }), road = E.TYPES[T3].F.findIndex(function(f){ return f.k === 'r'; });
  ok(/own wanderers/.test(E.why(S, {t:'place', x:c.x, y:c.y, r:c.r, f:meadow, k:'G'})), 'a goat must join your own wanderer');
  ok(/own wanderers/.test(E.why(S, {t:'place', x:c.x, y:c.y, r:c.r, f:road, k:'M'})), 'a mason must join your own wanderer');
  ok(/can’t go on/.test(E.why(S, {t:'place', x:c.x, y:c.y, r:c.r, f:road, k:'H'})), 'a hermit only goes to a shrine or herb garden');
  ok(/can’t go on/.test(E.why(S, {t:'place', x:c.x, y:c.y, r:c.r, f:road, k:'G'})), 'a goat only goes in a meadow');
  ok(/hermit is at home/.test(E.why(S, {t:'place', x:c.x, y:c.y, r:c.r, f:-1, k:'R'})), 'no recall without a hermit out');
  var G0 = E.TYPES.findIndex(function(T){ return T.n === 'Herb garden by the road'; }), gi = E.TYPES[G0].garden;
  S.tile = G0; var pg = E.placements(S)[0];
  ok(/can’t go on/.test(E.why(S, {t:'place', x:pg.x, y:pg.y, r:pg.r, f:gi, k:'W'})), 'wanderers never go in herb gardens');
  eq(E.why(S, {t:'place', x:pg.x, y:pg.y, r:pg.r, f:gi, k:'H'}), '', 'the hermit can go in a herb garden');
  eq(E.meepleOptions(S, pg.x, pg.y, pg.r).indexOf(gi), -1, 'wanderer spots leave out the garden');
  var fo = E.figureOptions(S, pg.x, pg.y, pg.r); eq(fo.H, [gi], 'hermit spots'); eq(fo.M, [], 'no mason spots without a wanderer'); ok(fo.T.length === fo.W.length && fo.T.length > 0, 'tall wanderer spots');
  // hermit out, then called home: scores 1 + neighbours now and comes back
  var S1 = E.apply(S, {t:'place', x:pg.x, y:pg.y, r:pg.r, f:gi, k:'H'});
  eq(S1.figs.A.H, 0, 'hermit placed'); eq(E.hermitAt(S1, 'A'), 1, 'hermit found');
  S1.cur = 'A'; S1.tile = T3; var pr = E.placements(S1).filter(function(p){ return Math.abs(p.x - pg.x) <= 1 && Math.abs(p.y - pg.y) <= 1; })[0];
  var fr = E.figureOptions(S1, pr.x, pr.y, pr.r); ok(fr.R && fr.R.k === 'g' && fr.R.pts === 1 + fr.R.ns && fr.R.ns >= 2, 'recall worth 1 + neighbours');
  var before = S1.score.A, S2 = E.apply(S1, {t:'place', x:pr.x, y:pr.y, r:pr.r, f:-1, k:'R'});
  eq(S2.figs.A.H, 1, 'hermit home'); eq(S2.score.A - before >= fr.R.pts, true, 'recall scored'); eq(S2.pts.A.g >= fr.R.pts, true, 'recall counted as herb garden');
  ok(S2.fx.some(function(e){ return e.k === 'score' && e.recall; }), 'recall effect');
})();
// values: great halls and taverns pay more finished, nothing unfinished; tall wanderers count two; goats pay 4
eq(E.value({k:'c', tiles:{size:3}, sh:1, hall:1}, false), 12, 'finished great hall village');
eq(E.value({k:'c', tiles:{size:3}, sh:1, hall:1}, true), 0, 'unfinished great hall village');
eq(E.value({k:'r', tiles:{size:4}, inn:1}, false), 8, 'finished tavern path');
eq(E.value({k:'r', tiles:{size:4}, inn:1}, true), 0, 'unfinished tavern path');
eq(E.value({k:'g', ns:5}, true), 6, 'unfinished herb garden'); eq(E.value({k:'g', ns:8}, false), 9, 'finished herb garden');
eq(E.payFor({k:'f', goat:{B:1}}, 9, 'B'), 12, 'goat pays 4 a village'); eq(E.payFor({k:'f', goat:{B:1}}, 9, 'A'), 9, 'others still 3');
(function(){
  var T = E.TYPES[20], m = function(s, k){ return k ? {s:s, f:0, k:k} : {s:s, f:0}; };
  var A = E.analyze(mk([[0,0,20,0,m('A','T')],[0,-1,20,0,m('B')],[0,1,20,0,m('B')]]));
  // three separate tiles not joined (straight paths N-S joined): all in one path
  var g = A.G.get(A.gOf(0, 0)); eq(g.mee.A, 2, 'tall wanderer counts two'); eq(E.winners(g), ['A', 'B'], 'two against a tall one ties');
  var A2 = E.analyze(mk([[0,0,20,0,m('A','M')],[0,1,20,0,m('B','G')]]));
  eq(E.held(A2.G.get(A2.gOf(0, 0))), false, 'masons and goats do not hold a feature');
})();
// random games with every mix of expansions and 2-5 players
var xgames = 0, xmoves = 0, bonuses = 0, recalls = 0, kinds = {W:0, T:0, M:0, G:0, H:0}, goodsPaid = 0;
for (var xo = 1; xo < 16; xo++) for (var np = 2; np <= 5; np++) for (var rep = 0; rep < 2; rep++){
  var gx = ''; for (var k3 = 0; k3 < 5; k3++) gx += Math.floor(R() * 36).toString(36);
  var Gx = {gid:gx, n:np, x:xo, moves:[]}, sx = [P.fresh(Gx)], Sx = sx[0], Lx = E.SEATS.slice(0, np), g3 = 0, ord = [], lastBonus = false, prevBonus = [];
  eq(Sx.x, xo, 'game keeps its options');
  while (Sx.phase === 'play' && g3++ < 400){
    if (R() < 0.05 && sx.length > 1){ Gx.moves.push('u'); sx = P.step(sx, 'u'); Sx = sx[sx.length - 1]; ord.pop(); prevBonus.pop(); continue; }
    var plx = E.placements(Sx); ok(plx.length > 0, 'a drawn tile always has a spot (x' + xo + ')');
    var cx = plx[Math.floor(R() * plx.length)], fo2 = E.figureOptions(Sx, cx.x, cx.y, cx.r), cand = [];
    E.FIGS.forEach(function(k){ fo2[k].forEach(function(f){ cand.push({k:k, f:f}); }); });
    if (fo2.R) cand.push({k:'R', f:-1});
    var W = E.meepleOptions(Sx, cx.x, cx.y, cx.r); eq(W, fo2.W, 'wanderer spots agree');
    var ch = (cand.length && R() < 0.6) ? cand[Math.floor(R() * cand.length)] : null;
    var ax = {t:'place', x:cx.x, y:cx.y, r:cx.r, f:ch && ch.k !== 'R' ? ch.f : -1}; if (ch && ch.k !== 'W') ax.k = ch.k;
    eq(E.why(Sx, ax), '', 'offered choice is legal');
    var cd = P.encode(ax); eq(P.decode(cd), ax, 'encode/decode with figures'); ok(cd.length === 7 && P.MOVE.test(cd), 'move code length');
    ok(('M' + gx + '00' + cd + 'x').length <= 16, 'message length');
    ord.push(Sx.cur); var mover = Sx.cur, wasBonus = !!Sx.bt;
    if (ch) kinds[ch.k === 'R' ? 'H' : ch.k] += ch.k === 'R' ? 0 : 1; if (ch && ch.k === 'R') recalls++;
    Gx.moves.push(cd); sx = P.step(sx, cd); Sx = sx[sx.length - 1];
    var gotBonus = Sx.fx.some(function(e){ return e.k === 'bonus'; });
    prevBonus.push(gotBonus);
    if (gotBonus){ bonuses++; ok(!wasBonus, 'no extra turn from an extra turn'); ok(Sx.phase !== 'play' || Sx.cur === mover, 'the mason gives the same player another turn'); }
    Lx.forEach(function(s){
      var on = Sx.placed.filter(function(p){ return p.m && p.m.s === s && !p.m.k; }).length; ok(on + Sx.left[s] === 7 && Sx.left[s] >= 0, 'wanderers conserved');
      Object.keys(Sx.figs[s]).forEach(function(k){ var o = Sx.placed.filter(function(p){ return p.m && p.m.s === s && p.m.k === k; }).length; ok(o + Sx.figs[s][k] === 1, 'special figure conserved ' + k); });
    });
    if (xo & 1){ var brookDone = Sx.placed.some(function(p){ return p.t === E.POND; }); ok(!!Sx.bk === !brookDone, 'brook open until the pond'); }
  }
  ok(Sx.phase === 'over', 'game ends (x' + xo + ', ' + np + 'p)');
  eq(Sx.placed.length + Sx.disc.length, E.total(xo), 'every tile placed or set aside (x' + xo + ')');
  ok(Sx.disc.every(function(t){ return E.TYPES[t].x !== 1; }), 'brook tiles are never set aside');
  if (xo & 1) ok(Sx.placed.slice(0, 11).every(function(p){ return E.TYPES[p.t].x === 1; }) && Sx.placed[10].t === E.POND, 'the brook is laid first, spring to pond');
  // turns: round the table, except a mason's extra turn
  var okOrder = true; for (var q = 1; q < ord.length; q++){ var want = prevBonus[q - 1] ? ord[q - 1] : Lx[(Lx.indexOf(ord[q - 1]) + 1) % np]; if (ord[q] !== want) okOrder = false; }
  ok(okOrder, 'turn order with extra turns (x' + xo + ', ' + np + 'p)');
  Lx.forEach(function(s){ var p = Sx.pts[s], f = Sx.fin[s], sum = 0; Object.keys(p).forEach(function(k){ sum += p[k] + f[k]; }); ok(sum === Sx.score[s], 'breakdown adds up (x' + xo + ')'); });
  if (xo & 8) E.GOODS.forEach(function(q){ var m = Math.max.apply(null, Lx.map(function(s){ return Sx.goods[s][q]; }));
    var paid = Sx.fx.filter(function(e){ return e.k === 'market' && e.gd === q; });
    if (m) { ok(paid.length === 1 && paid[0].who.join() === Lx.filter(function(s){ return Sx.goods[s][q] === m; }).join(), 'most ' + q + ' paid'); goodsPaid++; } else ok(!paid.length, 'no goods, no bonus'); });
  if (xo & 8){ var tot = {h:0, w:0, a:0}; Lx.forEach(function(s){ E.GOODS.forEach(function(q){ tot[q] += Sx.goods[s][q]; }); });
    var avail = {h:0, w:0, a:0}; Sx.placed.forEach(function(p){ (E.TYPES[p.t].gd || []).forEach(function(q){ avail[q]++; }); });
    ok(E.GOODS.every(function(q){ return tot[q] <= avail[q]; }), 'goods only from placed villages'); }
  var topx = Math.max.apply(null, Lx.map(function(s){ return Sx.score[s]; })), tiedx = Lx.filter(function(s){ return Sx.score[s] === topx; });
  ok(Sx.winner.draw ? tiedx.length > 1 : (tiedx.length === 1 && Sx.winner.who === tiedx[0]), 'winner (x' + xo + ')');
  var rx = P.replay(Gx); ok(P.stateHash(rx[rx.length - 1]) === P.stateHash(Sx), 'replay matches (x' + xo + ', ' + np + 'p)');
  var nm = {}; Lx.forEach(function(s){ nm[s] = 'P' + s; });
  var sn = P.parse(P.msgS({gid:gx, n:np, x:xo, role:'host', hostSeat:'A', names:nm, moves:Gx.moves}));
  ok(sn && sn.x === xo && sn.n === np && sn.moves.join('.') === Gx.moves.join('.'), 'snapshot round trip with options');
  var rs = P.replay({gid:gx, n:sn.n, x:sn.x, moves:sn.moves}); ok(P.stateHash(rs[rs.length - 1]) === P.stateHash(Sx), 'snapshot replays to the same game');
  xgames++; xmoves += Gx.moves.length;
}
ok(bonuses > 0 && recalls > 0 && kinds.T > 0 && kinds.M > 0 && kinds.G > 0 && kinds.H > 0 && goodsPaid > 0, 'random games exercised every figure ' + JSON.stringify(kinds) + ' bonuses ' + bonuses + ' recalls ' + recalls);
// protocol: options in N and S, figure kinds in move codes, original codes unchanged
eq(P.encode({t:'place', x:1, y:-2, r:3, f:2}), 'pi1hy32', 'original move code unchanged');
eq(P.decode('pi1hy32'), {t:'place', x:1, y:-2, r:3, f:2}, 'original move decodes as before');
eq(P.decode(P.encode({t:'place', x:0, y:1, r:2, f:-1, k:'R'})), {t:'place', x:0, y:1, r:2, f:-1, k:'R'}, 'recall code');
eq(P.encode({t:'place', x:0, y:1, r:1, f:3, k:'G'})[5], 'd', 'goat turn character');
eq(P.encode({t:'place', x:0, y:1, r:1, f:3, k:'W'}), P.encode({t:'place', x:0, y:1, r:1, f:3}), 'a wanderer is the original code');
['pi0hzk3', 'pi0hz4-', 'pi0hzo-'].forEach(function(c){ var th = false; try { P.decode(c); } catch(e){ th = true; } ok(th, 'bad figure code ' + c + ' rejected'); });
var Gx2 = {gid:'k3x9q', x:15, hostSeat:'B', names:{A:'Ana', B:'Benjamin'}, moves:[]};
var nx = P.msgN(Gx2); ok(nx.length <= 16 && nx === 'Nk3x9q1fBBenjami', 'N with options ' + nx);
var pnx = P.parse(nx); ok(pnx && pnx.x === 15 && pnx.hostSeat === 'B' && pnx.n === 2 && pnx.name === 'Benjami', 'N options parse');
ok(!/[A-E]/.test(nx[7]), 'an older app ignores an N with options');
var pn4 = P.parse(P.msgN({gid:'k3x9q', n:4, x:5, hostSeat:'A', names:{A:'Ana'}})); ok(pn4 && pn4.n === 4 && pn4.x === 5 && pn4.name === 'Ana', 'N options with 4 players');
eq(P.parse(P.msgN({gid:'k3x9q', hostSeat:'B', names:{B:'Benjamin'}})).x, 0, 'N without options');
var sx0 = P.parse(P.msgS({gid:'k3x9q', role:'host', hostSeat:'A', names:{A:'Ana', B:'Ben'}, moves:['pi0hz2-']}));
ok(sx0 && sx0.x === 0 && sx0.moves[0] === 'pi0hz2-', 'snapshot without options unchanged');
ok(P.msgS({gid:'k3x9q', role:'host', hostSeat:'A', names:{A:'Ana', B:'Ben'}, moves:[]}) === 'Sk3x9qA|Ana|Ben|', 'original snapshot text');
ok(P.msgS({gid:'k3x9q', x:9, role:'local', names:{A:'Ana', B:'Ben'}, moves:[]}) === 'Sk3x9qL9|Ana|Ben|', 'snapshot with options text');
print('expansion games ' + xgames + ', moves ' + xmoves + ', extra turns ' + bonuses + ', recalls ' + recalls + ', figures ' + JSON.stringify(kinds));
print('3-5 player games ' + many);
print('games ' + games + ', moves ' + totalMoves + ', set aside ' + discards + ', checks ' + checks);
if (!fails) print('ENGINE TESTS PASSED'); else print(fails + ' FAILURES');
