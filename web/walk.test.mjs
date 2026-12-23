// 실제 지형 데이터로 걷기를 검사한다: node web/walk.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createWalker } from './walk.js';
const at = f => new URL(`data/${f}`, import.meta.url), w = JSON.parse(readFileSync(at('world.json')));
const f32 = f => { const b = readFileSync(at(f)); return new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };
const heights = f32('height.bin'), sc = f32('scatter.bin'), [off, count] = w.layers.fir, solids = [];
for (let i = 0; i < count; i++) { const o = off + i * 9; solids.push([sc[o], sc[o + 2], .38 * sc[o + 7]]); }
const k = createWalker({ heights, n: w.n, extent: w.extent, walk: w.walk, pier: w.pier, solids }), P = w.pier;
const go = (x, z, dx, dz, m) => { for (let d = 0; d < m; d += .05) [x, z] = k.move(x, z, dx * .05, dz * .05); return [x, z]; };

let [x, z] = go(P.x - P.dx * 1.5, P.z - P.dz * 1.5, P.dx, P.dz, 30);  // 선착장으로 곧장 걷기
const along = (x - P.x) * P.dx + (z - P.z) * P.dz;
assert(k.onPier(x, z) && along > P.length - .6, `선착장 끝까지 가야 한다 (${along})`);
assert.equal(k.ground(x, z), P.deck); assert(k.terrain(x, z) < -1);
[x, z] = go(x, z, P.dz, -P.dx, 5); assert(k.onPier(x, z), '선착장 옆으로 떨어지지 않는다');
for (let a = 0; a < 360; a += 5) { const c = Math.cos(a / 57.2958), s = Math.sin(a / 57.2958);  // 바깥은 영역에 막히고, 안쪽은 호수를 헤엄쳐 가로지른다
  const o = go(c * 45, s * 45, c, s, 60); assert(Math.abs(o[0]) <= w.walk && Math.abs(o[1]) <= w.walk);
  const i = go(c * 45, s * 45, -c, -s, 60); assert(k.allowed(...i)); }
for (const [sx, sz, r] of solids.filter(s => Math.hypot(s[0], s[1]) < 50)) { const e = go(sx - 3, sz, 1, 0, 6); assert(solids.every(q => Math.hypot(e[0] - q[0], e[1] - q[1]) > q[2] + .2), '나무 속에 들어가지 않는다'); }
const fast = k.move(solids[0][0] - 1, solids[0][1], .5, 0); assert(Math.hypot(fast[0] - solids[0][0], fast[1] - solids[0][1]) >= solids[0][2]);
// 산책로 한 바퀴: 4방향 격자 탐색으로 호수를 완전히 돌 수 있는지 확인
const clear = (x, z) => k.terrain(x, z) > -.4 && k.allowed(x, z) && !k.onPier(x, z) && solids.every(q => Math.hypot(x - q[0], z - q[1]) > q[2] + .3), r0 = w.views.path.pos, seen = new Map(), queue = [[Math.round(r0[0]), Math.round(r0[2]), 0]]; let loop = false;
while (queue.length && !loop) { const [a, b, turn] = queue.shift(), id = `${a},${b}`; if (seen.has(id)) { if (Math.abs(seen.get(id) - turn) > 6) loop = true; continue; } if (!clear(a, b)) continue; seen.set(id, turn);
  for (const [p, q] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { let d = Math.atan2(b + q, a + p) - Math.atan2(b, a); d -= Math.round(d / 6.28319) * 6.28319; queue.push([a + p, b + q, turn + d]); } }
assert(loop, '호수를 한 바퀴 돌 수 있어야 한다');
// 물: 깊을수록 느려지고, 깊은 곳에서는 떠서 헤엄친다
let prev = null, swam = 0;
for (let r = 45; r > 0; r -= .1) { const px = r * Math.cos(1.2), pz = r * Math.sin(1.2), d = -k.terrain(px, pz), v = k.speed(px, pz, false), run = k.speed(px, pz, true);
  if (d <= 0) assert.equal(v, 2.1); else assert(v < 2.1 && v >= .9 - 1e-9 && run > v);
  if (d >= 1.3) { swam++; assert.equal(k.ground(px, pz), -1.3); assert.equal(k.wade(px, pz), 1); }
  if (prev) { assert(Math.abs(v - prev[1]) < .15, '속도가 갑자기 바뀌지 않는다'); if (d > prev[0] && prev[0] > 0) assert(v <= prev[1]); } prev = [d, v]; }
assert(swam > 50);
for (let q = -8; q <= 8; q += .5) for (const sgn of [1, -1]) { // 헤엄쳐서 선착장 속으로 들어가거나 위로 튀어 오르지 않는다
  const t = P.length / 2 + q, a0 = [P.x + P.dx * t + P.dz * 6 * sgn, P.z + P.dz * t - P.dx * 6 * sgn]; if (k.terrain(...a0) > -.4) continue;
  let p = a0; for (let i = 0; i < 200; i++) { p = k.move(...p, -P.dz * .05 * sgn, P.dx * .05 * sgn); assert(!k.onPier(...p) || k.terrain(...p) > -1, '깊은 물에서 선착장으로 올라서면 안 된다'); } }
console.log('걷기와 수영 검사 통과');
