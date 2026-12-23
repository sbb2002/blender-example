import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PointerLockControls } from 'three/addons/controls/PointerLockControls.js';
import * as S from './shaders.js';
import { createWalker } from './walk.js';

const $ = id => document.getElementById(id);
const panel = $('panel'), status = $('status'), go = $('go');
const SUN_GAIN = [2.3, 2.5, 2.8]; // 램프 + HDRI 태양의 합 / 램프. 구운 지면 밝기로 계산했고, HDRI 태양이 더 희다
const params = new URLSearchParams(location.search);

let failed = false;
function fail(err) {
  failed = true;
  console.error(err);
  panel.hidden = false; status.textContent = '풍경을 불러오지 못했습니다. 로컬 서버가 켜져 있는지, 브라우저의 하드웨어 가속이 켜져 있는지 확인해 주세요.';
  go.textContent = '다시 시도'; go.disabled = false; go.onclick = () => location.reload();
}

async function start() {
  const canvas = document.createElement('canvas'); document.body.prepend(canvas);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.toneMapping = THREE.AgXToneMapping; renderer.toneMappingExposure = 2 ** 1.12 /* Blender 노출 1.45에서 기준 이미지 평균 밝기에 맞춰 내린 값 */; renderer.info.autoReset = false;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(58, 1, .08, 420);

  // ---------- 불러오기 ----------
  const manager = new THREE.LoadingManager();
  manager.onProgress = (_, done, total) => { if (!failed) status.textContent = `풍경을 불러오는 중 ${Math.round(done / total * 100)}%`; };
  const get = async (url, kind) => { const r = await fetch(url); if (!r.ok) throw new Error(`${url} ${r.status}`); return r[kind](); };
  const texLoader = new THREE.TextureLoader(manager);
  const tex = (url, srgb, wrap = true) => texLoader.loadAsync(url).then(t => {
    if (srgb) t.colorSpace = THREE.SRGBColorSpace;
    if (wrap) t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = 4; return t;
  });
  const glb = url => new GLTFLoader(manager).loadAsync(url);
  const LEAF = ['twig', 'fern', 'grass_1', 'grass_2', 'flower', 'shrub'], SOLID = ['bark', 'trunk_a', 'trunk_b', 'trunk_c', 'rock_1', 'rock_2', 'log', 'stump', 'planks', 'poles'], FIR = ['fir_a', 'fir_b', 'fir_c'];
  const [world, light, imp, heightBuf, scatterBuf, forest, pierGlb, texList] = await Promise.all([
    get('data/world.json', 'json'), get('data/light.json', 'json'), get('data/impostors.json', 'json'), get('data/height.bin', 'arrayBuffer'), get('data/scatter.bin', 'arrayBuffer'),
    glb('models/forest.glb'), glb('models/pier.glb'),
    Promise.all([
      ...LEAF.map(n => [n + '_d', true]), ...SOLID.flatMap(n => [[n + '_d', true], [n + '_n', false]]), ...FIR.flatMap(n => [[n + '_far_d', true, false], [n + '_far_n', false, false]]),
      ...[0, 1, 2, 3].flatMap(i => [[`ground${i}_d`, true], [`ground${i}_n`, false]]), ['sky', true],
      ['../data/splat', false, false], ['../data/sun', false, false], ['../data/ambient', false, false],
    ].map(async ([n, ...a]) => [n, await tex(`textures/${n}.webp`, ...a)])),
  ]);
  const T = Object.fromEntries(texList), heights = new Float32Array(heightBuf), scatter = new Float32Array(scatterBuf), E = world.extent, N = world.n;
  T.sky.generateMipmaps = false; T.sky.minFilter = THREE.LinearFilter;
  const heightTex = new THREE.DataTexture(Uint16Array.from(heights, v => THREE.DataUtils.toHalfFloat(v)), N, N, THREE.RedFormat, THREE.HalfFloatType);
  heightTex.magFilter = heightTex.minFilter = THREE.LinearFilter; heightTex.needsUpdate = true;

  // ---------- 재질 ----------
  const U = { // 모든 재질이 같은 객체를 공유한다
    tSun: { value: T['../data/sun'] }, tAmb: { value: T['../data/ambient'] }, tHeight: { value: heightTex }, uSunDir: { value: new THREE.Vector3(...world.sun) },
    uSunCol: { value: new THREE.Vector3(...light.sun).multiply(new THREE.Vector3(...SUN_GAIN)) }, uAmbTop: { value: light.ambientScale }, uExtent: { value: E }, uTime: { value: 0 }, uMirror: { value: 0 },
  };
  const make = (sh, uniforms, extra) => new THREE.ShaderMaterial({ ...sh, uniforms: { ...U, ...uniforms }, ...extra });
  const v = x => ({ value: x }), NOFADE = new THREE.Vector4(-2, -1, 1e5, 2e5);
  const TRANS = { twig: .55, fern: .8, grass_1: .8, grass_2: .8, flower: .7, shrub: .8 };
  const TONE = { twig: [.6, .64, .52], log: [.42, .47, .45], stump: [.42, .47, .45] };
  const surface = (name, { shift = 0, wind = 0, treeH = 0, fade = NOFADE, plant = false, range = v(1e4), pier = false } = {}) => {
    const leaf = LEAF.includes(name), defines = {};
    if (leaf) defines.LEAF = 1; else defines.NORMALMAP = 1;
    if (plant) defines.PLANT = 1; if (pier) defines.PIER = 1;
    return make(S.object, { map: v(T[name + '_d']), nmap: v(T[name + '_n'] ?? null), uTone: v(new THREE.Vector3(...(TONE[name] ?? [1, 1, 1]))), uTrans: v(TRANS[name] ?? 0),
      uShift: v(shift), uWind: v(wind), uTreeH: v(treeH), uFade: v(fade), uRange: range }, { defines, side: leaf ? THREE.DoubleSide : THREE.FrontSide, alphaToCoverage: leaf });
  };

  // ---------- 지형 ----------
  const MIRROR = 1; // 물 반사에도 보이는 물체의 layer
  const hAt = (i, j) => heights[Math.min(N - 1, Math.max(0, j)) * N + Math.min(N - 1, Math.max(0, i))];
  const axis = []; for (let i = 0; i < N; i += Math.abs(i / 2 - E) < 48 ? 1 : 4) axis.push(i);
  if (axis.at(-1) !== N - 1) axis.push(N - 1);
  const terrainMat = make(S.terrain, { tSplat: v(T['../data/splat']), ...Object.fromEntries([0, 1, 2, 3].flatMap(i => [['d' + i, v(T[`ground${i}_d`])], ['n' + i, v(T[`ground${i}_n`])]])),
    tone: v(world.ground.map(g => new THREE.Vector3(...g.tone))), rep: v(world.ground.map(g => g.scale)) });
  const CH = 40;
  const buildTerrain = (axis, mirror) => {
  for (let cy = 0; cy < axis.length - 1; cy += CH) for (let cx = 0; cx < axis.length - 1; cx += CH) {
    const xs = axis.slice(cx, cx + CH + 1), ys = axis.slice(cy, cy + CH + 1), pos = [], nor = [], idx = [], n = new THREE.Vector3();
    for (const j of ys) for (const i of xs) {
      pos.push(i / 2 - E, hAt(i, j), E - j / 2);
      n.set(hAt(i - 1, j) - hAt(i + 1, j), 2, hAt(i, j + 1) - hAt(i, j - 1)).normalize(); nor.push(n.x, n.y, n.z);
    }
    for (let j = 0; j < ys.length - 1; j++) for (let i = 0; i < xs.length - 1; i++) { const a = j * xs.length + i, b = a + 1, c = a + xs.length, d = c + 1; idx.push(a, b, d, a, d, c); }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setIndex(idx);
    const m = new THREE.Mesh(g, terrainMat); if (mirror) m.layers.set(MIRROR); m.renderOrder = 2; scene.add(m);
  } };
  buildTerrain(axis, false); buildTerrain(Array.from({ length: Math.ceil(N / 6) + 1 }, (_, i) => Math.min(N - 1, i * 6)).filter((v, i, a) => v !== a[i - 1]), true); // 반사에는 3m 격자면 충분하다

  // ---------- 식생과 바위 ----------
  const parts = {}; // 모델 이름 -> [{geometry, material 이름}]
  for (const o of forest.scene.children) { const list = []; o.traverse(m => m.isMesh && list.push({ geometry: m.geometry, name: m.material.name })); parts[o.name] = list; }
  const read = name => { const [off, count] = world.layers[name], rows = []; for (let i = 0; i < count; i++) rows.push(scatter.subarray(off + i * 9, off + i * 9 + 9)); return rows; };
  const mat4 = new THREE.Matrix4(), P = new THREE.Vector3(), Q = new THREE.Quaternion(), C = new THREE.Vector3();
  const groups = []; // 매번 보이는 것만 골라 담는 인스턴스 묶음
  function addGroup(rows, model, opt, { near = 0, range, radius, mirror = false, order = 1 }) {
    if (!rows.length) return;
    const matrices = new Float32Array(rows.length * 16);
    rows.forEach((r, i) => mat4.compose(P.set(r[0], r[1], r[2]), Q.set(r[3], r[4], r[5], r[6]), C.setScalar(r[7])).toArray(matrices, i * 16));
    const attr = new THREE.InstancedBufferAttribute(new Float32Array(matrices), 16); attr.setUsage(THREE.DynamicDrawUsage);
    const meshes = parts[model].map(p => {
      const m = new THREE.InstancedMesh(p.geometry, surface(p.name, opt), rows.length); m.instanceMatrix = attr; m.frustumCulled = false; m.renderOrder = order; scene.add(m);
      if (mirror) { const low = rows.map((r, i) => r[1] < .5 ? i : -1).filter(i => i >= 0), a = new Float32Array(low.length * 16); if (!low.length) return m; low.forEach((i, k) => a.set(matrices.subarray(i * 16, i * 16 + 16), k * 16));
        const s = new THREE.InstancedMesh(p.geometry, m.material, low.length); s.instanceMatrix = new THREE.InstancedBufferAttribute(a, 16); s.frustumCulled = false; s.layers.set(MIRROR); scene.add(s); }
      return m;
    });
    const pos = new Float32Array(rows.length * 5); // x, y, z, 크기, 거리 배수
    rows.forEach((r, i) => { const f = r[0] * .731 + r[2] * .317; pos.set([r[0], r[1], r[2], r[7], opt.plant ? 1 + 1.4 * (f - Math.floor(f)) : 1], i * 5); });
    groups.push({ model, count: rows.length, pos, matrices, attr, meshes, near, range, radius });
  }
  const byVariant = (name, n) => { const out = Array.from({ length: n }, () => []); for (const r of read(name)) out[r[8]].push(r); return out; };

  // 전나무: 가까이 = 메시 2단계, 멀리 = 12방향 사진
  const R0 = 13, lod = { value: 36 }, fade0 = new THREE.Vector4(-2, -1, R0 - 2, R0), fade1 = new THREE.Vector4(R0 - 2, R0, 34, 36), fadeFar = new THREE.Vector4(34, 36, 0, 0);
  const HULL = [[.70, .875, .33], [.53, .69, .31], [.47, .645, .24]]; // 나무별 외곽선: 수관이 좁아지는 높이, 꼭대기, 꼭대기 폭. 빈 픽셀을 그리지 않는다
  const firRows = byVariant('fir', 3), farSets = [];
  firRows.forEach((rows, i) => {
    const [w, h, z0] = imp.firs[FIR[i]];
    addGroup(rows, FIR[i] + '_0', { shift: 1.4, wind: .0012, treeH: h, fade: fade0 }, { range: v(R0), radius: h * .8 });
    addGroup(rows, FIR[i] + '_1', { shift: 1.4, wind: .0012, treeH: h, fade: fade1 }, { near: R0 - 2, range: lod, radius: h * .8 });
    const quad = () => { const g = new THREE.InstancedBufferGeometry(); const [a, top, tw] = HULL[i], pos = [], uv = [], idx = [];
      [[.14, 0], [.14, .15], [.49, .25], [.49, a], [tw, top]].forEach(([x, y], k) => { pos.push(-x, y, 0, x, y, 0); uv.push(.5 - x, y, .5 + x, y); if (k) { const q = k * 2; idx.push(q - 2, q - 1, q + 1, q - 2, q + 1, q); } });
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx);
      g.setAttribute('aPos', new THREE.InstancedBufferAttribute(new Float32Array(rows.flatMap(r => [r[0], r[1], r[2], r[7]])), 4)); g.setAttribute('aYaw', new THREE.InstancedBufferAttribute(new Float32Array(rows.map(r => 2 * Math.atan2(r[4], r[6]))), 1)); g.instanceCount = rows.length; return g; };
    const far = make(S.impostor, { map: v(T[FIR[i] + '_far_d']), nmap: v(T[FIR[i] + '_far_n']), uTone: v(new THREE.Vector3(.66, .7, .6)), uTrans: v(.55), uFade: v(fadeFar), uSize: v(new THREE.Vector3(w, h, z0)), uViews: v(imp.views) }, { alphaToCoverage: true, side: THREE.DoubleSide });
    const main = new THREE.Mesh(quad(), far), mirror = new THREE.Mesh(quad(), far);
    main.frustumCulled = mirror.frustumCulled = false; main.renderOrder = 3; mirror.layers.set(MIRROR); scene.add(main, mirror);
    farSets.push({ rows, geometry: main.geometry, h });
  });
  const plantRange = { value: 30 }, fernRange = { value: 42 }, bushRange = { value: 60 };
  byVariant('sapling', 3).forEach((r, i) => addGroup(r, `sapling_${i}`, { shift: 1, wind: .003, plant: true, range: { value: 90 } }, { range: { value: 90 }, radius: 5 }));
  byVariant('shrub', 2).forEach((r, i) => addGroup(r, `shrub_${i}`, { shift: .8, wind: .01, plant: true, range: bushRange }, { range: bushRange, radius: 1.5 }));
  byVariant('fern', 4).forEach((r, i) => addGroup(r, `fern_${i}`, { wind: .02, plant: true, range: fernRange }, { range: fernRange, radius: 1 }));
  byVariant('grass', 8).forEach((r, i) => addGroup(r, `grass_${i}`, { wind: .05, plant: true, range: plantRange }, { range: plantRange, radius: 1 }));
  byVariant('flower', 5).forEach((r, i) => addGroup(r, `flower_${i}`, { wind: .04, plant: true, range: plantRange }, { range: plantRange, radius: .5 }));
  byVariant('rock', 13).forEach((r, i) => addGroup(r, `rock_${i}`, { shift: 1.3 }, { range: { value: 200 }, radius: 2, mirror: true }));
  addGroup(read('log'), 'log_0', { shift: 1.2 }, { range: { value: 120 }, radius: 4 });
  addGroup(read('stump'), 'stump_0', { shift: 1.2 }, { range: { value: 120 }, radius: 2 });
  pierGlb.scene.updateMatrixWorld(true);
  const pierMeshes = []; pierGlb.scene.traverse(m => m.isMesh && pierMeshes.push(m));
  for (const m of pierMeshes) { m.material = surface(m.material.name, { pier: true }); m.layers.enable(MIRROR); }
  scene.add(pierGlb.scene);

  const frustum = new THREE.Frustum(), sphere = new THREE.Sphere(), last = { p: new THREE.Vector3(1e9), q: new THREE.Quaternion() };
  function cull(force) { // 카메라가 조금이라도 움직였을 때만 다시 고른다
    if (!force && last.p.distanceToSquared(camera.position) < .16 && last.q.angleTo(camera.quaternion) < .03) return;
    last.p.copy(camera.position); last.q.copy(camera.quaternion);
    frustum.setFromProjectionMatrix(mat4.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse));
    const { x, y, z } = camera.position;
    const visible = (r, d, rad) => { sphere.center.set(r[0], r[1] + rad * .5, r[2]); sphere.radius = rad * r[7] + .5 + d * .05; return frustum.intersectsSphere(sphere); };
    for (const g of groups) {
      let n = 0; const far = g.range.value + .6, near = Math.max(0, g.near - .6);
      const p = g.pos, out = g.attr.array, src = g.matrices, far2 = far * far, near2 = near * near;
      for (let i = 0, k = 0; i < g.count; i++, k += 5) {
        const dx = p[k] - x, dz = p[k + 2] - z, h2 = dx * dx + dz * dz; if (h2 > far2) continue;
        const dy = p[k + 1] - y, d2 = h2 + dy * dy; if (d2 < near2 || d2 * p[k + 4] * p[k + 4] > far2) continue;
        sphere.center.set(p[k], p[k + 1] + g.radius * .5, p[k + 2]); sphere.radius = g.radius * p[k + 3] + .5 + Math.sqrt(d2) * .05; if (!frustum.intersectsSphere(sphere)) continue;
        for (let q = 0, o = n * 16, f = i * 16; q < 16; q++) out[o + q] = src[f + q];
        n++;
      }
      for (const m of g.meshes) { m.count = n; m.visible = n > 0; }
      g.attr.clearUpdateRanges(); g.attr.addUpdateRange(0, n * 16); g.attr.needsUpdate = true;
    }
    for (const f of farSets) { // 가까운 것부터 그려 가려진 픽셀 계산을 줄인다
      const list = []; for (const r of f.rows) { const d = Math.hypot(r[0] - x, r[1] - y, r[2] - z); if (d > fadeFar.x - .6 && visible(r, d, f.h * .8)) list.push([d, r]); }
      list.sort((a, b) => a[0] - b[0]); const p = f.geometry.attributes.aPos, w = f.geometry.attributes.aYaw;
      list.forEach(([, r], i) => { p.array.set([r[0], r[1], r[2], r[7]], i * 4); w.array[i] = 2 * Math.atan2(r[4], r[6]); }); p.needsUpdate = w.needsUpdate = true; f.geometry.instanceCount = list.length;
    }
  }

  // ---------- 하늘과 물 ----------
  const skyMesh = new THREE.Mesh(new THREE.SphereGeometry(10, 48, 24), make(S.sky, { map: v(T.sky) }, { side: THREE.BackSide, depthWrite: false, depthFunc: THREE.LessEqualDepth }));
  skyMesh.frustumCulled = false; skyMesh.renderOrder = 4; skyMesh.layers.enable(MIRROR); scene.add(skyMesh);
  const lake = new THREE.Sphere(new THREE.Vector3(), 36); // 호수가 화면에 없으면 반사를 그리지 않는다
  const RN = 256, rip = new Uint8Array(RN * RN * 4), waves = Array.from({ length: 48 }, (_, i) => { const a = i * 2.399, f = 2 + (i * 7 % 23), kx = Math.round(Math.cos(a) * f), ky = Math.round(Math.sin(a) * f); return [kx, ky, i * 1.7, 1 / Math.hypot(kx, ky, 1) ** .9]; });
  for (let y = 0; y < RN; y++) for (let x = 0; x < RN; x++) { let gx = 0, gy = 0; for (const [kx, ky, ph, a] of waves) { const c = Math.cos((kx * x + ky * y) / RN * 2 * Math.PI + ph) * a / Math.hypot(kx, ky, .1); gx += c * kx; gy += c * ky; } const o = (y * RN + x) * 4; rip[o] = 128 + 60 * Math.max(-2, Math.min(2, gx)); rip[o + 1] = 128 + 60 * Math.max(-2, Math.min(2, gy)); rip[o + 3] = 255; }
  const ripple = new THREE.DataTexture(rip, RN, RN); ripple.wrapS = ripple.wrapT = THREE.RepeatWrapping; ripple.magFilter = THREE.LinearFilter; ripple.minFilter = THREE.LinearMipmapLinearFilter; ripple.generateMipmaps = true; ripple.needsUpdate = true;
  const target = new THREE.WebGLRenderTarget(960, 540, { type: THREE.HalfFloatType }), mirrorCam = new THREE.PerspectiveCamera(), reflectM = new THREE.Matrix4(), dir = new THREE.Vector3(), up = new THREE.Vector3();
  mirrorCam.layers.set(MIRROR);
  const waterMesh = new THREE.Mesh(new THREE.PlaneGeometry(84, 84).rotateX(-Math.PI / 2), make(S.water, { tReflect: v(target.texture), tRipple: v(ripple), uReflect: v(reflectM) }, { transparent: true }));
  waterMesh.renderOrder = 5; scene.add(waterMesh);
  function drawReflection() {
    camera.getWorldDirection(dir); up.set(0, 1, 0).applyQuaternion(camera.quaternion); up.y *= -1;
    mirrorCam.position.copy(camera.position); mirrorCam.position.y *= -1; mirrorCam.up.copy(up);
    mirrorCam.lookAt(P.set(mirrorCam.position.x + dir.x, mirrorCam.position.y - dir.y, mirrorCam.position.z + dir.z)); mirrorCam.updateMatrixWorld();
    mirrorCam.projectionMatrix.copy(camera.projectionMatrix); mirrorCam.projectionMatrixInverse.copy(camera.projectionMatrixInverse);
    reflectM.set(.5, 0, 0, .5, 0, .5, 0, .5, 0, 0, .5, .5, 0, 0, 0, 1).multiply(mirrorCam.projectionMatrix).multiply(mirrorCam.matrixWorldInverse);
    U.uMirror.value = 1; renderer.setRenderTarget(target); renderer.clear(); renderer.render(scene, mirrorCam); renderer.setRenderTarget(null); U.uMirror.value = 0;
  }

  // ---------- 화질 자동 조절 ----------
  const LEVELS = [ // 화면 배율, 풀 거리, 고사리 거리, 나무 메시 거리, 반사 해상도
    [1, 34, 50, 36, 960], [.85, 30, 44, 30, 800], [.7, 26, 37, 25, 640], [.6, 21, 30, 21, 480], [.5, 16, 23, 17, 400]];
  let level = 1, drops = 0, holdUntil = 0, frames = 0, spent = 0, calm = 0;
  function resize() {
    const [scale, g, f, t, r] = LEVELS[level], w = innerWidth, h = innerHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1080 / h, 1920 / w > 1 ? 1e3 : 1920 / w) * scale); renderer.setSize(w, h, false);
    plantRange.value = g; fernRange.value = f; bushRange.value = f * 1.4; lod.value = t; fade1.z = fadeFar.x = t - 2; fade1.w = fadeFar.y = t; target.setSize(r, Math.round(r * h / w));
    camera.aspect = w / h; camera.updateProjectionMatrix(); cull(true);
  }
  function adapt(ms) { // 약 1초마다 평균을 보고 30FPS 아래면 낮추고, 충분히 여유로우면 한 단계 올린다
    if (ms > 250) return; frames++; spent += ms; if (spent < 1000) return;
    const avg = spent / frames; stats.ms = avg; frames = spent = 0;
    if (avg > 31 && level < LEVELS.length - 1) { level++; calm = 0; holdUntil = performance.now() + 8000 * ++drops; resize(); } // 자주 떨어질수록 다시 올리는 데 신중해진다
    else if (avg < 18 && level > 0 && performance.now() > holdUntil) { if (++calm > 4) { level--; calm = 0; resize(); } } else calm = 0;
  }
  const stats = { ms: 0, get level() { return level; }, get calls() { return renderer.info.render.calls; }, get triangles() { return renderer.info.render.triangles; } };

  // ---------- 걷기 ----------
  const solids = [];
  firRows.flat().forEach(r => solids.push([r[0], r[2], .38 * r[7]])); read('sapling').forEach(r => solids.push([r[0], r[2], .12]));
  read('stump').forEach(r => solids.push([r[0], r[2], .6 * r[7]]));
  read('log').forEach(r => { for (const k of [-1.5, -.75, 0, .75, 1.5]) { P.set(k, 0, 0).applyQuaternion(Q.set(r[3], r[4], r[5], r[6])).multiplyScalar(r[7]); solids.push([r[0] + P.x, r[2] + P.z, .45 * r[7]]); } });
  read('rock').forEach(r => { const g = parts[`rock_${r[8]}`][0].geometry; g.boundingBox ?? g.computeBoundingBox(); const s = g.boundingBox.getSize(P); if (s.y * r[7] > .4) solids.push([r[0], r[2], (s.x + s.z) * .21 * r[7]]); });
  const walker = createWalker({ heights, n: N, extent: E, walk: world.walk, pier: world.pier, solids });
  const eye = world.eye, start0 = world.views.pier;
  const player = { x: start0.pos[0], z: start0.pos[2], y: 0 }; player.y = walker.ground(player.x, player.z);
  camera.position.set(player.x, player.y + eye, player.z); camera.lookAt(...start0.target);
  const controls = new PointerLockControls(camera, canvas); controls.pointerSpeed = .8;
  const keys = new Set(), MOVE = { KeyW: [0, 1], ArrowUp: [0, 1], KeyS: [0, -1], ArrowDown: [0, -1], KeyA: [-1, 0], ArrowLeft: [-1, 0], KeyD: [1, 0], ArrowRight: [1, 0] };
  const vel = new THREE.Vector2(), calmMotion = matchMedia('(prefers-reduced-motion: reduce)').matches; let walking = false, stride = 0, swimTime = 0;
  addEventListener('keydown', e => { if (!walking) return; if (MOVE[e.code]) e.preventDefault(); keys.add(e.code); }); addEventListener('keyup', e => keys.delete(e.code)); addEventListener('blur', () => keys.clear());
  function setWalking(on) { walking = on; panel.hidden = on; keys.clear(); if (!on) { status.textContent = ''; go.textContent = '이어서 걷기'; go.focus(); } }
  function step(dt) {
    let f = 0, s = 0; for (const k of keys) if (MOVE[k]) { s += MOVE[k][0]; f += MOVE[k][1]; }
    const l = Math.hypot(f, s) || 1, wade = walker.wade(player.x, player.z), speed = walker.speed(player.x, player.z, keys.has('ShiftLeft') || keys.has('ShiftRight')); f = Math.sign(f) && f / l; s = Math.sign(s) && s / l;
    camera.getWorldDirection(dir); const h = Math.hypot(dir.x, dir.z) || 1, fx = dir.x / h, fz = dir.z / h, e = 1 - Math.exp(-(9 - 6.5 * wade) * dt); // 물속에서는 천천히 붙고 천천히 멈춘다
    vel.x += ((fx * f - fz * s) * speed - vel.x) * e; vel.y += ((fz * f + fx * s) * speed - vel.y) * e;
    const [x, z] = walker.move(player.x, player.z, vel.x * dt, vel.y * dt), went = Math.hypot(x - player.x, z - player.z);
    player.x = x; player.z = z; player.y += (walker.ground(x, z) - player.y) * (1 - Math.exp(-12 * dt)); stride += went; swimTime += dt;
    camera.position.set(x, player.y + eye + (calmMotion ? 0 : Math.sin(stride * 4.2) * .022 * Math.min(1, Math.hypot(vel.x, vel.y) / 2) * (1 - wade) + Math.sin(swimTime * 1.9) * .04 * wade ** 4), z); // 걸음 흔들림이 물결에 뜬 흔들림으로 바뀐다
  }

  // 마우스 고정이 안 되는 환경에서는 끌어서 둘러본다
  const euler = new THREE.Euler(0, 0, 0, 'YXZ'); let drag = false;
  canvas.addEventListener('pointerdown', () => { drag = walking && !controls.isLocked; }); addEventListener('pointerup', () => { drag = false; });
  addEventListener('pointermove', e => { if (!drag) return; euler.setFromQuaternion(camera.quaternion); euler.y -= e.movementX * .003; euler.x = Math.max(-1.5, Math.min(1.5, euler.x - e.movementY * .003)); camera.quaternion.setFromEuler(euler); });
  controls.addEventListener('unlock', () => setWalking(false)); addEventListener('keydown', e => { if (e.code === 'Escape' && walking && !controls.isLocked) setWalking(false); });
  const lock = async () => { try { await canvas.requestPointerLock(); } catch (e) { console.info('마우스 고정 불가, 끌어서 보기로 전환', e.name); } };
  go.onclick = () => { setWalking(true); lock(); };
  canvas.addEventListener('click', () => { if (walking && !controls.isLocked) lock(); }); // Esc 직후에는 브라우저가 고정을 잠시 거부하므로 클릭으로 다시 시도
  canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); renderer.setAnimationLoop(null); document.exitPointerLock?.(); fail(new Error('WebGL context lost')); });

  // ?view=pier|path|shore : 기준 이미지와 같은 시점으로 고정해 비교한다
  const view = Object.hasOwn(world.views, params.get('view') ?? '') ? world.views[params.get('view')] : null, fixed = params.has('level');
  if (view) { camera.position.set(...view.pos); camera.fov = 2 * Math.atan(18 / view.lens * 9 / 16) * 180 / Math.PI; camera.lookAt(...view.target); player.x = view.pos[0]; player.z = view.pos[2]; player.y = view.pos[1] - eye; panel.hidden = true; }
  if (fixed) level = Math.max(0, Math.min(LEVELS.length - 1, +params.get('level') || 0));
  camera.updateMatrixWorld(); resize(); addEventListener('resize', resize);
  let prev = performance.now();
  function frame(now) {
    const ms = now - prev; prev = now; const dt = Math.min(ms, 100) / 1000; if (!calmMotion) U.uTime.value += dt;
    if (walking) step(dt); camera.updateMatrixWorld(); cull(); renderer.info.reset(); if (camera.position.y > 0 && frustum.intersectsSphere(lake)) drawReflection(); renderer.render(scene, camera); if (!fixed) adapt(ms);
  }
  await renderer.compileAsync(scene, camera); frame(prev); renderer.setAnimationLoop(frame);
  status.textContent = ''; go.disabled = false; go.focus();
  window.forest = { player, camera, keys, stats, walker, world, setWalking, step, scene, groups, renderer, cull, drawReflection }; // 점검용
}
start().catch(fail);
