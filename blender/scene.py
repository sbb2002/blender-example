"""늦은 오후 숲속 호수 장면을 만들고 기준 시점 3곳을 렌더한다. 단위 m, Z가 위, 수면 z=0.

blender -b --factory-startup -P blender/scene.py -- [build|preview|final] [pier path shore]
build는 렌더 없이 .blend와 web/data만 쓴다.
"""
import json, sys, time
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
FINAL = "final" in args
WALK = 60     # 걸을 수 있는 영역의 절반 (120m x 120m)
EXTENT = 130  # 배경까지 포함한 지형의 절반
EYE = 1.65
rng = np.random.default_rng(11)
hdr = bpy.data.images.load(str(ASSETS / "qwantani_late_afternoon_puresky/env.hdr"))


# ---------- 태양 방향: HDRI에서 가장 밝은 지점 ----------
def find_sun():
    w, h = hdr.size
    px = np.empty(w * h * 4, "f4"); hdr.pixels.foreach_get(px)
    row, col = np.unravel_index(px.reshape(h, w, 4)[..., :3].sum(-1).argmax(), (h, w))
    phi, el = ((col + .5) / w - .5) * 2 * np.pi, ((row + .5) / h - .5) * np.pi
    return Vector((np.cos(phi) * np.cos(el), -np.sin(phi) * np.cos(el), np.sin(el)))  # Blender: u = -atan2(y, x) / 2pi + .5


SUN = find_sun()
S2 = np.array([SUN.x, SUN.y]) / np.hypot(SUN.x, SUN.y)
print("SUN", tuple(SUN), "elev", np.degrees(np.arcsin(SUN.z)))


# ---------- 지형 함수 ----------
def noise(x, y, scale, seed):
    g = np.random.default_rng(seed).uniform(0, 2 * np.pi, (128, 128))
    x, y = np.asarray(x) / scale + 57.3, np.asarray(y) / scale + 41.7
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    u, v = x - i, y - j
    d = lambda a, b: np.cos(g[(i + a) % 128, (j + b) % 128]) * (u - a) + np.sin(g[(i + a) % 128, (j + b) % 128]) * (v - b)
    s, t = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    return np.clip(.5 + .75 * ((d(0, 0) * (1 - s) + d(1, 0) * s) * (1 - t) + (d(0, 1) * (1 - s) + d(1, 1) * s) * t), 0, 1)


def fbm(x, y, scale, seed):
    return sum(noise(x, y, scale / 2**k, seed + k) * w for k, w in enumerate((.55, .28, .17)))


def step(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def shore(x, y):
    """물가에서의 대략적 거리. 음수면 물속"""
    a = np.arctan2(y, x)
    return np.hypot(x, y) - (27 + 5 * np.cos(2 * a + .6) + 2.5 * np.sin(3 * a + 1) + 1.2 * np.sin(5 * a)) - 2 * (noise(x, y, 7, 5) - .5)


def trail(x, y):
    """산책로 중심선까지의 대략적 거리"""
    a = np.arctan2(y, x)
    return np.abs(shore(x, y) - (10 + 4 * np.sin(3 * a + 2) + 1.5 * np.sin(7 * a)))


def height(x, y):
    s = shore(x, y)
    base = np.where(s < 0, -2.4 * step(0, 9, -s), .8 * step(0, 8, s)) + .05 * np.clip(s, -1, 1)
    hills = 24 * step(12, 90, s) * (.3 + fbm(x, y, 55, 11))
    bumps = (fbm(x, y, 8, 21) - .5) * 1.5 * step(1, 8, s) * (.15 + .85 * step(.8, 3, trail(x, y)))
    return base + hills + bumps


def meadow(x, y):  # 1 = 풀밭, 0 = 숲
    return np.clip(step(.48, .58, fbm(x, y, 26, 31)) * step(60, 40, shore(x, y)) + step(6, 2, shore(x, y)), 0, 1)


r = np.linspace(10, 50, 4000)  # 선착장: 태양 반대편 물가에서 태양 쪽으로
r0 = r[np.argmax(shore(-S2[0] * r, -S2[1] * r) > .6)]
PIER, PIER_LEN, DECK = -S2 * r0, 11.6, .62


def pier_dist(x, y):
    dx, dy = x - PIER[0], y - PIER[1]
    t = np.clip(dx * S2[0] + dy * S2[1], -10, PIER_LEN)
    return np.hypot(dx - t * S2[0], dy - t * S2[1])


# ---------- 재질 ----------
def nodes_of(mat):
    try: mat.use_nodes = True
    except AttributeError: pass
    return mat.node_tree.nodes, mat.node_tree.links


GROUND = (  # 소재, 마스크, 반복 배율, 색 보정. web/main.js도 같은 값을 world.json으로 받는다.
    ("brown_mud_leaves_01", None, 1, (.62, .58, .46)), ("leafy_grass", "m_grass", .9, (.36, .50, .22)),
    ("forrest_ground_01", "m_path", 1.1, (.56, .47, .36)), ("ganges_river_pebbles", "m_shore", 1.2, (.46, .47, .42)))


def multiply(nt, socket, color):
    k = nt.nodes.new("ShaderNodeMix"); k.data_type, k.blend_type = "RGBA", "MULTIPLY"; k.inputs["Factor"].default_value = 1
    c = [q for q in k.inputs if q.type == "RGBA"]; c[1].default_value = (*color, 1); nt.links.new(socket, c[0])
    return next(q for q in k.outputs if q.type == "RGBA")


def ground_material():
    m = bpy.data.materials.new("ground"); N, L = nodes_of(m); N.clear()
    out, bsdf = N.new("ShaderNodeOutputMaterial"), N.new("ShaderNodeBsdfPrincipled")
    L.new(bsdf.outputs[0], out.inputs[0])
    uv = N.new("ShaderNodeUVMap"); uv.uv_map = "UVMap"
    col = nor = rough = None

    def mix(a, b, f):
        n = N.new("ShaderNodeMix"); n.data_type = "RGBA"
        L.new(f, n.inputs["Factor"])
        c = [s for s in n.inputs if s.type == "RGBA"]
        L.new(a, c[0]); L.new(b, c[1])
        return next(s for s in n.outputs if s.type == "RGBA")

    big = N.new("ShaderNodeTexNoise"); big.inputs["Scale"].default_value = .35  # 반복 무늬를 깨는 얼룩
    L.new(uv.outputs[0], big.inputs["Vector"])
    ramp = N.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = .44, .56
    L.new(big.outputs[0], ramp.inputs[0])
    for tex, mask, scale, tone in GROUND:
        got = []
        for kind in ("diff", "nor", "rough"):
            img = bpy.data.images.load(str(ASSETS / tex / f"{kind}.jpg"), check_existing=True)
            if kind != "diff": img.colorspace_settings.name = "Non-Color"
            pair = []
            for sc, rot in ((scale, 0), (scale * .63, 1.1)):
                mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (sc,) * 3; mp.inputs["Rotation"].default_value[2] = rot if kind != "nor" else 0
                L.new(uv.outputs[0], mp.inputs[0])
                t = N.new("ShaderNodeTexImage"); t.image = img; L.new(mp.outputs[0], t.inputs[0]); pair.append(t.outputs[0])
            got.append(mix(*pair, ramp.outputs[0]))
        got[0] = multiply(m.node_tree, got[0], tone)
        if mask is None: col, nor, rough = got
        else:
            at = N.new("ShaderNodeAttribute"); at.attribute_name = mask
            col, nor, rough = (mix(a, b, at.outputs["Fac"]) for a, b in zip((col, nor, rough), got))
    wet = N.new("ShaderNodeAttribute"); wet.attribute_name = "m_wet"
    dark = N.new("ShaderNodeRGB"); dark.outputs[0].default_value = (.05, .05, .028, 1)
    col = mix(col, dark.outputs[0], wet.outputs["Fac"])
    nm = N.new("ShaderNodeNormalMap"); nm.uv_map = "UVMap"; nm.inputs["Strength"].default_value = 1.6
    L.new(nor, nm.inputs["Color"]); L.new(nm.outputs[0], bsdf.inputs["Normal"])
    L.new(col, bsdf.inputs["Base Color"]); L.new(rough, bsdf.inputs["Roughness"])
    return m


def water_material():
    m = bpy.data.materials.new("water"); N, L = nodes_of(m); N.clear()
    out, mixn = N.new("ShaderNodeOutputMaterial"), N.new("ShaderNodeMixShader")
    tr, gl, fr = N.new("ShaderNodeBsdfTransparent"), N.new("ShaderNodeBsdfAnisotropic"), N.new("ShaderNodeFresnel")
    tr.inputs[0].default_value = (.30, .38, .27, 1); gl.inputs["Roughness"].default_value = .03; fr.inputs["IOR"].default_value = 1.33
    geo, prev = N.new("ShaderNodeNewGeometry"), None
    for sc, st, dist in ((.55, .35, .05), (3.2, .3, .012)):  # 큰 물결, 잔물결
        n, b = N.new("ShaderNodeTexNoise"), N.new("ShaderNodeBump")
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = sc, 3
        b.inputs["Strength"].default_value, b.inputs["Distance"].default_value = st, dist
        L.new(geo.outputs["Position"], n.inputs["Vector"]); L.new(n.outputs[0], b.inputs["Height"])
        if prev: L.new(prev, b.inputs["Normal"])
        prev = b.outputs[0]
    L.new(prev, gl.inputs["Normal"]); L.new(prev, fr.inputs["Normal"])
    L.new(fr.outputs[0], mixn.inputs[0]); L.new(tr.outputs[0], mixn.inputs[1]); L.new(gl.outputs[0], mixn.inputs[2])
    L.new(mixn.outputs[0], out.inputs[0])
    return m


# ---------- 장면 ----------
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
scene = bpy.context.scene
root = scene.collection


def add_mesh(name, verts, faces, mat):
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); me.materials.append(mat)
    me.shade_smooth()
    o = bpy.data.objects.new(name, me); root.objects.link(o)
    return o


ax = np.r_[np.arange(-EXTENT, -44, .5), np.arange(-44, 44, .25), np.arange(44, EXTENT + .1, .5)]  # 물가는 0.25m, 바깥은 0.5m
n = len(ax)
X, Y = np.meshgrid(ax, ax); x, y = X.ravel(), Y.ravel()
idx = np.arange(n * n).reshape(n, n)
quads = np.stack([idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]], -1).reshape(-1, 4)
terrain = add_mesh("terrain", np.c_[x, y, height(x, y)].tolist(), quads.tolist(), ground_material())
uvl = terrain.data.uv_layers.new(name="UVMap")
uvl.data.foreach_set("uv", (np.c_[x, y][quads.ravel()] / 2.4).astype("f4").ravel())


def masks(x, y):
    s, wob = shore(x, y), (fbm(x, y, 2.5, 81) - .5) * 1.4
    return dict(m_grass=np.maximum(meadow(x, y) * step(.2, .55, fbm(x, y, 4, 91) + .25 * meadow(x, y)), .85 * step(.36, .52, fbm(x, y, 5, 95))), m_path=step(1.5, .6, trail(x, y) + wob),
                    m_shore=step(2.4, .8, s + wob), m_wet=.75 * step(.3, -4, s) + .35 * step(.7, 0, s))


for name, v in masks(x, y).items():
    terrain.data.attributes.new(name, "FLOAT", "POINT").data.foreach_set("value", np.clip(v, 0, 1).astype("f4"))
w = 42
add_mesh("water", [(-w, -w, 0), (w, -w, 0), (w, w, 0), (-w, w, 0)], [(0, 1, 2, 3)], water_material())


def load(blend, names):
    with bpy.data.libraries.load(str(ASSETS / blend / f"{blend}.blend"), link=False) as (src, dst):
        missing = set(names) - set(src.objects)
        assert not missing, missing
        dst.objects = list(names)
    return list(dst.objects)


def pick(blend, test):
    with bpy.data.libraries.load(str(ASSETS / blend / f"{blend}.blend"), link=False) as (src, _):
        return [o for o in src.objects if test(o)]


def scatter(count, spacing, prob, rmax, scale):
    """확률로 거른 뒤 spacing보다 가까운 것을 버린다. 결과: x, y, 회전, 크기"""
    p = rng.uniform(-rmax, rmax, (count, 2)); a, b = p.T
    p = p[(rng.random(count) < prob(a, b)) & (pier_dist(a, b) > 1.5 + spacing / 2)]
    grid, keep = {}, []
    for q in p:
        c = (int(q[0] // spacing), int(q[1] // spacing))
        if all((q[0] - k[0])**2 + (q[1] - k[1])**2 > spacing**2 for i in (-1, 0, 1) for j in (-1, 0, 1) for k in grid.get((c[0] + i, c[1] + j), ())):
            grid.setdefault(c, []).append(q); keep.append(q)
    keep = np.array(keep)
    return np.c_[keep, rng.uniform(0, 2 * np.pi, len(keep)), rng.uniform(*scale, len(keep))]


web_layers = {}


def place(name, sources, pts, sink=0., tilt=0.):
    col = bpy.data.collections.new(name); root.children.link(col)
    e = .3
    z = height(pts[:, 0], pts[:, 1])
    nx, ny = -(height(pts[:, 0] + e, pts[:, 1]) - z) / e, -(height(pts[:, 0], pts[:, 1] + e) - z) / e
    pickv = rng.integers(0, len(sources), len(pts))
    rec = []
    for (px, py, rot, sc), pz, a, b, k in zip(pts, z, nx, ny, pickv):
        o = bpy.data.objects.new(name, sources[k].data)
        q = Vector((0, 0, 1)).rotation_difference(Vector((a * tilt, b * tilt, 1)).normalized())
        o.matrix_world = Matrix.Translation((px, py, pz - sink * sc)) @ q.to_matrix().to_4x4() @ Matrix.Rotation(rot, 4, "Z") @ Matrix.Scale(sc, 4)
        col.objects.link(o)
        t, qq, _ = o.matrix_world.decompose()
        rec.append((t.x, t.z, -t.y, qq.x, qq.z, -qq.y, qq.w, sc, k))  # three.js 좌표(Y가 위)
    web_layers[name] = np.array(rec, "<f4")
    print("PLACE", name, len(pts))


def patches(name, sources, count, radius, variants, scale):
    """여러 포기를 합친 원형 묶음. 배치 개수를 줄인다."""
    out = []
    for v in range(variants):
        verts, loops, starts, uvs, off = [], [], [], [], 0
        for _ in range(count):
            me = sources[rng.integers(len(sources))].data
            co = np.empty(len(me.vertices) * 3, "f4"); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
            a, d, sc, t = rng.uniform(0, 6.283), radius * np.sqrt(rng.random()), rng.uniform(*scale), rng.uniform(0, 6.283)
            R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
            verts.append(co @ R.T * sc + [d * np.cos(t), d * np.sin(t), 0])
            li = np.empty(len(me.loops), "i4"); me.loops.foreach_get("vertex_index", li)
            ls = np.empty(len(me.polygons), "i4"); me.polygons.foreach_get("loop_start", ls)
            uv = np.empty(len(me.loops) * 2, "f4"); me.uv_layers[0].data.foreach_get("uv", uv)
            starts.append(ls + sum(map(len, loops))); loops.append(li + off); uvs.append(uv); off += len(co)
        me = bpy.data.meshes.new(f"{name}_{v}")
        V, Lp, St = np.concatenate(verts), np.concatenate(loops), np.concatenate(starts)
        me.vertices.add(len(V)); me.vertices.foreach_set("co", V.astype("f4").ravel())
        me.loops.add(len(Lp)); me.loops.foreach_set("vertex_index", Lp)
        me.polygons.add(len(St)); me.polygons.foreach_set("loop_start", St)
        me.uv_layers.new(name=sources[0].data.uv_layers[0].name).data.foreach_set("uv", np.concatenate(uvs))
        me.materials.append(sources[0].data.materials[0]); me.update(calc_edges=True); me.shade_smooth()
        assert not me.validate(), name
        out.append(bpy.data.objects.new(me.name, me))
    return out


S, T, M = shore, trail, meadow
fir = load("fir_tree_01", [f"fir_tree_01_{k}_LOD1" for k in "abc"])
sap = load("fir_sapling_medium", [f"fir_sapling_medium_{k}_LOD1" for k in "abc"])
fern = load("fern_02", [f"fern_02_{k}" for k in "abcd"])
g1 = load("grass_medium_01", pick("grass_medium_01", lambda o: o.endswith("LOD1") and "geo" not in o and any(k in o for k in ("tall", "mid", "small"))) or pick("grass_medium_01", lambda o: o.endswith("LOD0") and any(k in o for k in ("tall", "small"))))
g2 = load("grass_medium_02", [f"grass_medium_02_{k}" for k in "abcde"])
flower = load("celandine_01", [f"celandine_01_{k}_LOD1" for k in "abcde"])
shrub = load("shrub_02", [f"shrub_02_{k}_LOD0" for k in "ab"])
rocks = load("rock_moss_set_01", [f"rock_moss_set_01_rock0{k}" for k in range(1, 7)]) + load("rock_moss_set_02", [f"rock_moss_set_02_rock{k:02d}" for k in range(7, 14)])
log, stump = load("dead_tree_trunk_02", ["dead_tree_trunk_02_LOD0"]), load("tree_stump_01", ["tree_stump_01"])

for o in (*log, *stump):
    nt = o.data.materials[0].node_tree
    bs = next(k for k in nt.nodes if k.type == "BSDF_PRINCIPLED").inputs["Base Color"]
    nt.links.new(multiply(nt, bs.links[0].from_socket, (.42, .47, .45)), bs)

firs = scatter(9000, 3.7, lambda x, y: (S(x, y) > 4.5) * (T(x, y) > 2.3) * (.62 - .6 * M(x, y)), EXTENT - 3, (.95, 1.6))
place("fir", fir, firs, sink=.1)
place("sapling", sap, scatter(2600, 2.6, lambda x, y: (S(x, y) > 5) * (T(x, y) > 2.2) * .3, 115, (.2, .65)), sink=.05)
place("shrub", shrub, scatter(9000, 1.8, lambda x, y: (S(x, y) > 2.5) * (T(x, y) > 1.8) * .3, 105, (.6, 1.3)), sink=.03)
place("fern", fern, scatter(130000, .5, lambda x, y: (S(x, y) > 2.5) * (T(x, y) > 1.2) * (.8 - .65 * M(x, y)) * step(.36, .52, noise(x, y, 7, 61)), 95, (.8, 1.6)), sink=.02, tilt=.8)
grass_a, grass_b = patches("grass_a", g1, 34, .6, 4, (1.0, 1.7)), patches("grass_b", g2, 26, .6, 4, (.9, 1.5))
place("grass", grass_a + grass_b, scatter(60000, .62, lambda x, y: (S(x, y) > .7) * (T(x, y) > 1.25) * np.clip(.4 + .7 * M(x, y), 0, 1), 72, (.8, 1.25)), sink=.02, tilt=1)
place("flower", flower, scatter(16000, .35, lambda x, y: (S(x, y) > 1.5) * (T(x, y) > 1) * M(x, y) * step(.5, .62, noise(x, y, 6, 71)), 65, (1.0, 1.6)), tilt=1)
place("rock", rocks, np.r_[scatter(1100, 1.5, lambda x, y: (np.abs(S(x, y)) < 1.8) * .8, 45, (.18, .75)),
                           scatter(700, 4, lambda x, y: (S(x, y) > 5) * (T(x, y) > 2.4) * .16, 75, (.4, 1.2))], sink=.2, tilt=.7)
place("log", log, scatter(400, 13, lambda x, y: (S(x, y) > 5) * (T(x, y) > 2.8) * (T(x, y) < 12) * .5, 60, (.9, 1.4)), sink=.12, tilt=1)
place("stump", stump, scatter(400, 9, lambda x, y: (S(x, y) > 4) * (T(x, y) > 1.8) * (T(x, y) < 10) * .5, 60, (.7, 1.1)), sink=.05, tilt=1)

# 선착장: 모듈을 이어 붙인다. 모듈 상판 높이는 메시에서 잰다.
sections = load("modular_wooden_pier", [f"modular_wooden_pier_section_{k}" for k in ("02", "03")])
yaw = np.arctan2(S2[1], S2[0]) - np.pi / 2
for i in range(4):
    src = sections[i % 2]; o = src.copy(); root.objects.link(o)
    bb = np.array([v.co for v in src.data.vertices])
    ctr, top = (bb.min(0) + bb.max(0)) / 2, 2.69
    d = 1.3 + i * 2.89
    o.matrix_world = Matrix.Translation((*(PIER + S2 * d), DECK)) @ Matrix.Rotation(yaw, 4, "Z") @ Matrix.Translation((-ctr[0], -ctr[1], -top))
    if i == 0: print("PIERBOX", bb.min(0), bb.max(0))

# ---------- 빛 ----------
world = scene.world or bpy.data.worlds.new("World"); scene.world = world
try: world.use_nodes = True
except AttributeError: pass
N, L = world.node_tree.nodes, world.node_tree.links; N.clear()
out, mx, lp = N.new("ShaderNodeOutputWorld"), N.new("ShaderNodeMixShader"), N.new("ShaderNodeLightPath")
bgs = []
sky = bpy.data.images.load(str(ASSETS / "qwantani_late_afternoon_puresky/sky.jpg"))
for img, st in ((hdr, 2.0), (sky, 1.3)):
    t, b = N.new("ShaderNodeTexEnvironment"), N.new("ShaderNodeBackground"); t.image = img
    b.inputs["Strength"].default_value = st; L.new(t.outputs[0], b.inputs[0]); bgs.append(b)
L.new(lp.outputs["Is Camera Ray"], mx.inputs[0]); L.new(bgs[0].outputs[0], mx.inputs[1]); L.new(bgs[1].outputs[0], mx.inputs[2]); L.new(mx.outputs[0], out.inputs[0])
lamp = bpy.data.lights.new("sun", "SUN"); lamp.energy, lamp.angle, lamp.color = 9, np.radians(.6), (1, .80, .56)
lo = bpy.data.objects.new("sun", lamp); lo.rotation_euler = SUN.to_track_quat("Z", "Y").to_euler(); root.objects.link(lo)


# ---------- 기준 시점: 모두 걸어서 갈 수 있는 위치, 눈높이 ----------
def polar_trail(a):  # 각도 a에서 산책로 위의 점
    rr = np.linspace(15, 58, 3000); xx, yy = rr * np.cos(a), rr * np.sin(a)
    k = np.argmin(trail(xx, yy)); return np.array([xx[k], yy[k]])


def polar_shore(a, dist):
    rr = np.linspace(10, 58, 3000); xx, yy = rr * np.cos(a), rr * np.sin(a)
    k = np.argmax(shore(xx, yy) > dist); return np.array([xx[k], yy[k]])


A = np.arctan2(S2[1], S2[0])
side = np.array([-S2[1], S2[0]])
cand = np.linspace(0, 2 * np.pi, 120, endpoint=False)  # 숲이 가장 짙은 산책로 구간
dense = [(np.hypot(*(firs[:, :2] - polar_trail(a)).T) < 12).sum() for a in cand]
a2 = cand[int(np.argmax(dense))]
p1, p2, p3 = PIER - S2 * 1.5 + side * .3, polar_trail(a2), polar_shore(A + np.radians(100), 2.0)
views = {
    "pier": (p1, max(float(height(*p1)), DECK) + EYE, [*(S2 * 22 + side * 7), 1.6], 26),
    "path": (p2, float(height(*p2)) + EYE, [*polar_trail(a2 + .22), 0], 28),
    "shore": (p3, float(height(*p3)) + EYE, [*(PIER + S2 * 5), 1.2], 28),
}
views["path"][2][2] = float(height(*views["path"][2][:2])) + 1.5
for name, (p, z, target, lens) in views.items():
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name)); root.objects.link(cam)
    cam.location = (*p, z); cam.data.lens = lens; cam.data.clip_end = 600
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    print("VIEW", name, tuple(cam.location), "nearest fir", np.hypot(*(firs[:, :2] - p).T).min())
    assert np.abs(p).max() < WALK and np.hypot(*(firs[:, :2] - p).T).min() > 1.5, name

# ---------- 점검 ----------
on = trail(x, y) < .6
assert height(x[on], y[on]).min() > .1, "산책로가 물에 잠김"
assert np.abs(np.c_[x, y][on]).max() < WALK, "산책로가 영역을 벗어남"
assert height(*(PIER + S2 * PIER_LEN)) < -1, "선착장 끝이 얕음"
assert trail(firs[:, 0], firs[:, 1]).min() > 2.2, "나무가 길을 막음"

# ---------- 웹 데이터 ----------
WEB = ROOT / "web/data"; WEB.mkdir(parents=True, exist_ok=True)
g = np.linspace(-EXTENT, EXTENT, EXTENT * 4 + 1)  # 0.5m 균일 격자, 행 = Blender y
height(*np.meshgrid(g, g)).astype("<f4").tofile(WEB / "height.bin")
g = ((np.arange(1024) + .5) / 1024 * 2 - 1) * EXTENT
np.save(ROOT / "blender/splat.npy", (np.stack(list(masks(*np.meshgrid(g, g)).values()), -1).clip(0, 1) * 255).astype("u1"))
index, off = {}, 0
for k, v in web_layers.items(): index[k] = [off, len(v)]; off += v.size
np.concatenate([v.ravel() for v in web_layers.values()]).tofile(WEB / "scatter.bin")
json.dump(dict(extent=EXTENT, walk=WALK, eye=EYE, n=EXTENT * 4 + 1, layers=index, sun=[SUN.x, SUN.z, -SUN.y],
               pier=dict(x=PIER[0], z=-PIER[1], dx=S2[0], dz=-S2[1], length=PIER_LEN, deck=DECK),
               ground=[dict(tex=t, scale=c, tone=q) for t, _, c, q in GROUND],
               views={k: dict(pos=[p[0], z, -p[1]], target=[t[0], t[2], -t[1]], lens=l) for k, (p, z, t, l) in views.items()}),
          open(WEB / "world.json", "w"), default=float)

# ---------- 렌더 ----------
R, C = scene.render, scene.cycles
R.engine = "CYCLES"; C.device = "CPU"
R.resolution_x, R.resolution_y, R.resolution_percentage = 1920, 1080, 100 if FINAL else 25
C.samples, C.adaptive_threshold, C.use_adaptive_sampling = (40, .04, True) if FINAL else (12, .1, True)
C.use_denoising = True; C.max_bounces, C.transparent_max_bounces, C.sample_clamp_indirect = 6, 24, 5
R.use_persistent_data = False; R.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "AgX"; scene.view_settings.look = "AgX - Medium High Contrast"; scene.view_settings.exposure = 1.45
# 공기 원근: 거리(mist pass)에 따라 따뜻한 빛을 섞는다. 웹에서는 같은 색의 fog로 옮긴다.
# ponytail: 부피 산란이 아니라 빛줄기는 없다. CPU 렌더 시간이 허용되면 volume으로 교체.
bpy.context.view_layer.use_pass_mist = True
world.mist_settings.start, world.mist_settings.depth, world.mist_settings.falloff = 8, 170, "LINEAR"
ng = bpy.data.node_groups.new("haze", "CompositorNodeTree"); scene.compositing_node_group = ng
ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
rl, mixc, mul, go = (ng.nodes.new(t) for t in ("CompositorNodeRLayers", "ShaderNodeMix", "ShaderNodeMath", "NodeGroupOutput"))
mul.operation = "MULTIPLY"; mul.inputs[1].default_value = .17
mixc.data_type = "RGBA"; ci = [k for k in mixc.inputs if k.type == "RGBA"]; ci[1].default_value = (.60, .50, .34, 1)
dn = ng.nodes.new("CompositorNodeDenoise")  # 잎 가장자리의 안개 값 노이즈 제거
ng.links.new(rl.outputs["Mist"], dn.inputs[0]); ng.links.new(dn.outputs[0], mul.inputs[0]); ng.links.new(mul.outputs[0], mixc.inputs["Factor"]); ng.links.new(rl.outputs["Image"], ci[0])
ng.links.new(next(k for k in mixc.outputs if k.type == "RGBA"), go.inputs[0])
scene.camera = bpy.data.objects["pier"]
bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / "blender/forest_lake.blend"), compress=True)
for name in [] if "build" in args else [v for v in views if v in args] or list(views):
    scene.camera = bpy.data.objects[name]
    R.filepath = str(ROOT / "renders" / (f"{name}.png" if FINAL else f"preview_{name}.png"))
    t = time.time(); bpy.ops.render.render(write_still=True); print("RENDER", name, round(time.time() - t), "s")
