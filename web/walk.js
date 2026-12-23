// 지면 높이와 충돌. DOM이 없어 node로도 검사한다: node web/walk.test.mjs
const BODY = .28, CLIMB = -.4, SWIM = 1.3; // 몸 반지름, 선착장에 오르내릴 수 있는 바닥 높이, 몸이 뜨는 물 깊이

export function createWalker({ heights, n, extent, walk, pier, solids }) {
  const cell = 4, grid = new Map(), key = (x, z) => Math.floor(x / cell) * 4096 + Math.floor(z / cell);
  for (const s of solids) { const k = key(s[0], s[1]); grid.has(k) ? grid.get(k).push(s) : grid.set(k, [s]); }

  function terrain(x, z) {
    const u = Math.min(n - 1.001, Math.max(0, (x + extent) * 2)), v = Math.min(n - 1.001, Math.max(0, (extent - z) * 2)), i = u | 0, j = v | 0, a = u - i, b = v - j, h = (p, q) => heights[q * n + p];
    return (h(i, j) * (1 - a) + h(i + 1, j) * a) * (1 - b) + (h(i, j + 1) * (1 - a) + h(i + 1, j + 1) * a) * b;
  }
  function onPier(x, z, end = -.3, side = .95) {
    const dx = x - pier.x, dz = z - pier.z, t = dx * pier.dx + dz * pier.dz, s = dx * pier.dz - dz * pier.dx;
    return t > -.1 && t < pier.length + end && Math.abs(s) < side;
  }
  const ground = (x, z) => onPier(x, z) ? Math.max(pier.deck, terrain(x, z)) : Math.max(-SWIM, terrain(x, z)); // 깊은 곳에서는 바닥 대신 물에 떠 있다
  const wade = (x, z) => Math.min(1, Math.max(0, -ground(x, z) / SWIM)); // 0 = 물 밖, 1 = 수영
  const speed = (x, z, run) => { const k = wade(x, z); return (run ? 4.6 : 2.1) * (1 - k) + (run ? 1.5 : .9) * k; }; // 깊을수록 느려져 수영 속도로 이어진다
  const allowed = (x, z) => Math.abs(x) <= walk && Math.abs(z) <= walk && (onPier(x, z) || terrain(x, z) > CLIMB || !onPier(x, z, .4, 1.6)); // 깊은 쪽 선착장 둘레는 양쪽에서 막는다

  function pushOut(x, z) {
    for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (const [sx, sz, r] of grid.get(key(x + a * cell, z + b * cell)) ?? []) {
      const dx = x - sx, dz = z - sz, d = Math.hypot(dx, dz), min = r + BODY;
      if (d < min) { const k = d > 1e-6 ? min / d : 0; x = k ? sx + dx * k : sx + min; z = sz + dz * k; }
    }
    return [x, z];
  }
  function move(x, z, dx, dz) {
    const parts = Math.max(1, Math.ceil(Math.hypot(dx, dz) / .15)); // 빠르게 움직여도 나무를 통과하지 않게 나눠 걷는다
    for (let i = 0; i < parts; i++) for (const [ax, az] of [[dx, dz], [dx, 0], [0, dz]]) { // 막히면 벽을 따라 미끄러진다
      const [px, pz] = pushOut(x + ax / parts, z + az / parts);
      if (allowed(px, pz)) { x = px; z = pz; break; }
    }
    return [x, z];
  }
  return { ground, terrain, onPier, wade, speed, allowed, move };
}
