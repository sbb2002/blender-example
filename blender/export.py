"""웹용 파일을 만든다. 메모리를 아끼려고 단계를 나눴다.

blender -b --factory-startup -P blender/export.py -- textures   텍스처 WebP
blender -b --factory-startup -P blender/export.py -- models     경량 모델 GLB
blender -b --factory-startup -P blender/export.py -- impostors  먼 전나무용 12방향 이미지 (models 이후)
blender -b blender/forest_lake.blend -P blender/export.py -- bake  햇빛 그림자 + 간접광 (scene.py build 이후)
"""
import json
import sys
from pathlib import Path
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ASSETS, WEB = ROOT / "assets", ROOT / "web"
MODE = sys.argv[-1]
rng = np.random.default_rng(3)
VIEWS, CELL_W, CELL_H = 12, 340, 1024
FIRS = [f"fir_{k}" for k in "abc"]


def pixels(img):
    a = np.empty(img.size[0] * img.size[1] * 4, "f4"); img.pixels.foreach_get(a)
    return a.reshape(img.size[1], img.size[0], 4)


def srgb(a):
    a = a.clip(0, 1)
    return np.where(a < .0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - .055)


def save(path, arr, quality=82, data=False):
    """0~1 배열(아래쪽 행이 먼저)을 WebP로 저장"""
    h, w, c = arr.shape
    img = bpy.data.images.new("out", w, h, alpha=c == 4)
    if data: img.colorspace_settings.name = "Non-Color"
    full = np.ones((h, w, 4), "f4"); full[..., :c] = arr
    img.pixels.foreach_set(full.ravel()); img.file_format = "WEBP"; img.filepath_raw = str(path)
    img.save(quality=quality); bpy.data.images.remove(img)
    print("SAVED", path.name, w, h, path.stat().st_size // 1000, "KB")


# ---------- 텍스처: 이름 -> (폴더, 파일 접두사, 해상도, 투명 여부, 노멀 여부) ----------
TEX = {
    "twig": ("fir_tree_01", "fir_tree_01_twig", 1024, 1, 0), "bark": ("fir_tree_01", "fir_tree_01_bark", 1024, 0, 1),
    **{f"trunk_{k}": ("fir_tree_01", f"fir_tree_01_trunk_{k}", 1024, 0, 1) for k in "abc"},
    "fern": ("fern_02", "fern_02", 1024, 1, 0), "grass_1": ("grass_medium_01", "grass_medium_01", 1024, 1, 0),
    "grass_2": ("grass_medium_02", "grass_medium_02", 512, 1, 0), "flower": ("celandine_01", "celandine_01", 512, 1, 0),
    "shrub": ("shrub_02", "shrub_02", 512, 1, 0), "rock_1": ("rock_moss_set_01", "rock_moss_set_01", 1024, 0, 1),
    "rock_2": ("rock_moss_set_02", "rock_moss_set_02", 1024, 0, 1), "log": ("dead_tree_trunk_02", "dead_tree_trunk_02", 1024, 0, 1),
    "stump": ("tree_stump_01", "tree_stump_01", 1024, 0, 1), "planks": ("modular_wooden_pier", "modular_wooden_pier_planks", 1024, 0, 1),
    "poles": ("modular_wooden_pier", "modular_wooden_pier_poles", 1024, 0, 1),
}


def textures():
    out = WEB / "textures"; out.mkdir(parents=True, exist_ok=True)

    def read(folder, prefix, kind, size, raw):
        f = next(p for p in (ASSETS / folder).rglob(f"{prefix}{kind}*") if p.suffix in (".jpg", ".png", ".exr"))
        img = bpy.data.images.load(str(f))
        if raw: img.colorspace_settings.name = "Non-Color"
        if img.size[0] != size: img.scale(size, size)
        a, linear = pixels(img), img.is_float and not raw; bpy.data.images.remove(img)
        if linear: a[..., :3] = srgb(a[..., :3])  # 16비트 PNG는 선형 값으로 읽힌다
        return a

    for name, (folder, prefix, size, alpha, nor) in TEX.items():
        d = read(folder, prefix, "_diff", size, False)[..., :3]
        # 완전 투명 픽셀은 WebP가 색을 지워 테두리가 검어지므로 알파 최솟값을 남긴다
        if alpha: d = np.dstack([d, np.maximum(read(folder, prefix, "_alpha", size, True)[..., 0], 2 / 255)])
        save(out / f"{name}_d.webp", d)
        if nor: save(out / f"{name}_n.webp", read(folder, prefix, "_nor", size, True)[..., :3], 88, True)
    for i, t in enumerate(("brown_mud_leaves_01", "leafy_grass", "forrest_ground_01", "ganges_river_pebbles")):
        save(out / f"ground{i}_d.webp", read(t, "diff", "", 1024, False)[..., :3])
        save(out / f"ground{i}_n.webp", read(t, "nor", "", 1024, True)[..., :3], 88, True)
    sky = bpy.data.images.load(str(ASSETS / "qwantani_late_afternoon_puresky/sky.jpg")); sky.scale(4096, 2048)
    save(out / "sky.webp", pixels(sky)[..., :3], 88); bpy.data.images.remove(sky)
    save(WEB / "data/splat.webp", np.load(ROOT / "blender/splat.npy")[..., :3] / 255, 90, True)  # 풀, 길, 물가


# ---------- 모델 ----------
MATS = {"fir_tree_01_bark": "bark", "fir_tree_01_dead_branches": "bark", "fir_sapling_medium_branches": "bark", "fir_sapling_medium_branches_dead": "bark",
        "fir_tree_01_twig": "twig", "fir_sapling_medium_twigs": "twig", **{f"fir_tree_01_trunk_{k}": f"trunk_{k}" for k in "abc"},
        "fern_02": "fern", "grass_medium_01": "grass_1", "grass_medium_02": "grass_2", "celandine_01": "flower", "shrub_02": "shrub",
        "rock_moss_set_01": "rock_1", "rock_moss_set_02": "rock_2", "dead_tree_trunk_02": "log", "tree_stump_01": "stump",
        "modular_wooden_pier_planks": "planks", "modular_wooden_pier_poles": "poles"}
UV_SCALE = {"fir_tree_01_bark": (1.2, .1), "fir_sapling_medium_branches": (1.2, .1), "fir_sapling_medium_branches_dead": (.8, .8)}


def load(folder, names):
    assert len(set(names)) == len(names)  # 중복 이름은 Blender를 비정상 종료시킨다
    with bpy.data.libraries.load(str(ASSETS / folder / f"{folder}.blend")) as (src, dst):
        assert not set(names) - set(src.objects), set(names) - set(src.objects)
        dst.objects = list(names)
    return list(dst.objects)


def arrays(me):
    """삼각형 메시를 numpy로: 위치, 모서리별 정점/UV, 면별 재질"""
    me.calc_loop_triangles(); T = me.loop_triangles
    co = np.empty(len(me.vertices) * 3, "f4"); me.vertices.foreach_get("co", co)
    v, l, m = (np.empty(len(T) * k, "i4") for k in (3, 3, 1))
    T.foreach_get("vertices", v); T.foreach_get("loops", l); T.foreach_get("material_index", m)
    if me.uv_layers:
        uv = np.empty(len(me.loops) * 2, "f4"); me.uv_layers[0].data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)[l]
    else:  # 전나무는 UV가 일반 속성으로 저장돼 있다
        a = me.attributes["UVMap"]; k = 3 if a.data_type == "FLOAT_VECTOR" else 2
        uv = np.empty(len(a.data) * k, "f4"); a.data.foreach_get("vector", uv)
        uv = uv.reshape(-1, k)[l if a.domain == "CORNER" else v][:, :2]
    names = np.array([x.name.split(".")[0] for x in me.materials])[m]
    uv = uv.reshape(-1, 3, 2).copy()
    for n, sc in UV_SCALE.items(): uv[names == n] *= sc
    return co.reshape(-1, 3), v.reshape(-1, 3), uv, np.array([MATS[n] for n in names])


def build(name, co, tri, uv, mat, smooth=True):
    used, inv = np.unique(tri, return_inverse=True); tri = inv.reshape(-1, 3); co = co[used]
    me = bpy.data.meshes.new(name); me.from_pydata(co.tolist(), [], tri.tolist())
    kinds = sorted(set(mat))
    for k in kinds: me.materials.append(bpy.data.materials.get(k) or bpy.data.materials.new(k))
    me.polygons.foreach_set("material_index", np.searchsorted(kinds, mat).astype("i4"))
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", uv.astype("f4").ravel())
    if smooth: me.shade_smooth()
    me.update()
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    return o


def decimate(o, faces):
    if len(o.data.polygons) > faces:
        md = o.modifiers.new("d", "DECIMATE"); md.ratio = faces / len(o.data.polygons); md.use_collapse_triangulate = True
        dg = bpy.context.evaluated_depsgraph_get(); me = bpy.data.meshes.new_from_object(o.evaluated_get(dg)); o.modifiers.clear(); o.data = me
    return o


def islands(n, tri):
    """면이 이어진 덩어리 번호 (잎가지 하나하나)"""
    lab = np.arange(n)
    while True:
        m = lab[tri].min(1); new = lab.copy(); np.minimum.at(new, tri.ravel(), np.repeat(m, 3)); new = new[new]
        if (new == lab).all(): return lab[tri[:, 0]]
        lab = new


def thin(parts, keep, grow):
    """잎가지 일부만 남기고 키워서, 부피는 유지하고 면 수를 줄인다"""
    co, tri, uv, mat = parts; leaf = mat == "twig"
    lab = islands(len(co), tri); ids = np.unique(lab[leaf]); chosen = ids[rng.random(len(ids)) < keep]
    ok = ~leaf | np.isin(lab, chosen); co = co.copy()
    lt = tri[leaf & ok]; ll = lab[leaf & ok]; vi, first = np.unique(lt, return_index=True); vl = np.repeat(ll, 3)[first]
    _, g = np.unique(vl, return_inverse=True); cnt = np.bincount(g)
    ctr = np.stack([np.bincount(g, co[vi, k]) / cnt for k in range(3)], -1)[g]
    co[vi] = ctr + (co[vi] - ctr) * grow
    return co, tri[ok], uv[ok], mat[ok]


def tree(name, parts, trunk_faces, branch_keep, branch_ratio):
    """줄기, 가지, 잎을 따로 줄인다. 한꺼번에 줄이면 줄기가 뭉개진다."""
    co, tri, uv, mat = parts; lab = islands(len(co), tri); obs = []
    for m in sorted(set(mat)):
        ok = mat == m
        if m == "bark":
            ids, cnt = np.unique(lab[ok], return_counts=True)
            ok &= np.isin(lab, ids[(rng.random(len(ids)) < branch_keep) | (cnt > 500)])
        o = build(name + m, co, tri[ok], uv[ok], mat[ok]); n = ok.sum()
        if m != "twig": decimate(o, trunk_faces if m != "bark" else n * branch_ratio)
        obs.append(o)
    return join(name, obs)


def join(name, obs):
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs: o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]; bpy.ops.object.join(); obs[-1].name = name
    return obs[-1]


def models():
    done = []
    for k, src in zip("abc", load("fir_tree_01", [f"fir_tree_01_{k}_LOD2" for k in "abc"])):
        p = arrays(src.data)
        done.append(tree(f"fir_{k}_0", thin(p, min(1, 16000 / (p[3] == "twig").sum()), 1.15), 2600, .8, .6))
        done.append(tree(f"fir_{k}_1", thin(p, min(1, 6500 / (p[3] == "twig").sum()), 1.6), 700, .4, .5))
    for i, src in enumerate(load("fir_sapling_medium", [f"fir_sapling_medium_{k}_LOD2" for k in "abc"])):
        done.append(tree(f"sapling_{i}", thin(arrays(src.data), .6, 1.25), 0, .8, .3))
    simple = [("fern", "fern_02", [f"fern_02_{k}" for k in "abcd"], 380), ("shrub", "shrub_02", [f"shrub_02_{k}_LOD2" for k in "ab"], 1200),
              ("flower", "celandine_01", [f"celandine_01_{k}_LOD2" for k in "abcde"], 150),
              ("log", "dead_tree_trunk_02", ["dead_tree_trunk_02_LOD2"], 4000), ("stump", "tree_stump_01", ["tree_stump_01"], 3000)]
    for name, folder, names, faces in simple:
        for i, src in enumerate(load(folder, names)): done.append(decimate(build(f"{name}_{i}", *arrays(src.data)), faces))
    rocks = load("rock_moss_set_01", [f"rock_moss_set_01_rock0{k}" for k in range(1, 7)]) + load("rock_moss_set_02", [f"rock_moss_set_02_rock{k:02d}" for k in range(7, 14)])
    for i, src in enumerate(rocks): done.append(decimate(build(f"rock_{i}", *arrays(src.data)), 1500))
    # 풀 묶음: scene.py의 변형 번호(0~3 = grass_a, 4~7 = grass_b)와 짝을 맞춘다
    g1 = [arrays(o.data) for o in load("grass_medium_01", [f"grass_medium_01_{k}_LOD2" for k in ("tall_a", "tall_b", "tall_c", "mid_b")])]
    g2 = [arrays_dec(o, 170) for o in load("grass_medium_02", [f"grass_medium_02_{k}" for k in "abcde"])]
    for v in range(8):
        src, count, lo, hi = (g1, 15, 1.2, 2.0) if v < 4 else (g2, 9, 1.1, 1.8)
        C, T, U, M, off = [], [], [], [], 0
        for _ in range(count):
            co, tri, uv, mat = src[rng.integers(len(src)) if v > 3 or rng.random() < .3 else rng.integers(3)]
            a, t, d, sc = rng.uniform(0, 6.283), rng.uniform(0, 6.283), .6 * np.sqrt(rng.random()), rng.uniform(lo, hi)
            c, s = np.cos(a), np.sin(a)
            C.append(co @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) * sc + [d * np.cos(t), d * np.sin(t), 0]); T.append(tri + off); U.append(uv); M.append(mat); off += len(co)
        done.append(build(f"grass_{v}", np.concatenate(C), np.concatenate(T), np.concatenate(U), np.concatenate(M)))
    bpy.ops.object.select_all(action="DESELECT")
    for o in done:
        o.select_set(True); print("MODEL", o.name, len(o.data.polygons), [m.name for m in o.data.materials])
    (WEB / "models").mkdir(exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(WEB / "models/forest.glb"), use_selection=True, export_materials="EXPORT", export_image_format="NONE", export_yup=True, export_animations=False)
    print("GLB", (WEB / "models/forest.glb").stat().st_size // 1000, "KB")


def arrays_dec(o, faces):
    p = arrays(o.data); t = decimate(build("tmp", *p), faces); q = t.data
    names = [m.name for m in q.materials]; MATS.update({n: n for n in names})
    r = arrays(q); bpy.data.objects.remove(t)
    return r


# ---------- 먼 전나무: 12방향에서 찍은 색과 노멀 ----------
def web_material(name, normal):
    m = bpy.data.materials.new(name + "_shot"); m.use_nodes = True; N, L = m.node_tree.nodes, m.node_tree.links; N.clear()
    out, em, tr, mx = (N.new(f"ShaderNode{k}") for k in ("OutputMaterial", "Emission", "BsdfTransparent", "MixShader"))
    img = N.new("ShaderNodeTexImage"); img.image = bpy.data.images.load(str(WEB / f"textures/{name}_d.webp"), check_existing=True)
    if normal:
        at = N.new("ShaderNodeNewGeometry"); v = N.new("ShaderNodeVectorTransform"); v.vector_type, v.convert_from, v.convert_to = "NORMAL", "WORLD", "OBJECT"
        ma = N.new("ShaderNodeVectorMath"); ma.operation = "MULTIPLY_ADD"; ma.inputs[1].default_value = ma.inputs[2].default_value = (.5,) * 3
        L.new(at.outputs["Normal"], v.inputs[0]); L.new(v.outputs[0], ma.inputs[0]); L.new(ma.outputs[0], em.inputs[0])
    else: L.new(img.outputs[0], em.inputs[0])
    if name == "twig":
        cut = N.new("ShaderNodeMath"); cut.operation = "GREATER_THAN"; cut.inputs[1].default_value = .4; L.new(img.outputs[1], cut.inputs[0]); L.new(cut.outputs[0], mx.inputs[0])
    else: mx.inputs[0].default_value = 1
    L.new(tr.outputs[0], mx.inputs[1]); L.new(em.outputs[0], mx.inputs[2]); L.new(mx.outputs[0], out.inputs[0])
    return m


def impostors():
    """한 카메라 앞에 12방향으로 돌린 나무를 나란히 세워 한 번에 찍는다. i번 칸 = 나무를 Z축으로 -i*30도 돌린 모습"""
    sc = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=str(WEB / "models/forest.glb"))
    trees = {k: bpy.data.objects[f"{k}_0"] for k in FIRS}
    for o in list(bpy.data.objects):
        if o not in trees.values(): bpy.data.objects.remove(o)
    cam = bpy.data.objects.new("c", bpy.data.cameras.new("c")); sc.collection.objects.link(cam); sc.camera = cam
    sc.render.engine = "CYCLES"; sc.cycles.samples, sc.cycles.max_bounces, sc.cycles.transparent_max_bounces, sc.cycles.use_denoising = 6, 1, 32, False
    sc.render.film_transparent = True; sc.view_settings.view_transform = "Raw"; sc.render.resolution_x, sc.render.resolution_y = CELL_W * VIEWS, CELL_H
    sc.render.image_settings.file_format, sc.render.image_settings.color_mode, sc.render.image_settings.color_depth = "OPEN_EXR", "RGBA", "32"
    meta = {}
    for o in trees.values(): o.hide_render = True
    for k, o in trees.items():
        co = np.empty(len(o.data.vertices) * 3, "f4"); o.data.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
        # GLB를 다시 읽으면 메시 좌표는 Z가 위로 복원된다
        rad, z0, z1 = np.hypot(co[:, 0], co[:, 1]).max(), co[:, 2].min(), co[:, 2].max()
        H = max((z1 - z0) * 1.02, 2 * rad * 1.04 * CELL_H / CELL_W); W = H * CELL_W / CELL_H
        meta[k] = [float(W), float(H), float(z0)]
        copies = []
        for i in range(VIEWS):
            c = bpy.data.objects.new("v", o.data); c.location = (W * (i + .5), 0, 0); c.rotation_euler = (0, 0, -i * 2 * np.pi / VIEWS); sc.collection.objects.link(c); copies.append(c)
        cam.data.type = "ORTHO"; cam.data.ortho_scale = W * VIEWS; cam.location = (W * VIEWS / 2, -50, z0 + H / 2); cam.rotation_euler = (np.pi / 2, 0, 0); cam.data.clip_end = 200
        base = [m.name.split(".")[0] for m in o.data.materials]
        for normal in (False, True):
            for i, b in enumerate(base): o.data.materials[i] = web_material(b, normal)
            f = ROOT / "renders/shot.exr"; sc.render.filepath = str(f); bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(str(f)); a = pixels(img); bpy.data.images.remove(img); f.unlink()
            al = a[..., 3:]; rgb = np.where(al > .003, a[..., :3] / np.maximum(al, .003), np.nan)
            for _ in range(24):  # 투명한 곳으로 색을 번지게 해서 축소 시 검은 테두리를 막는다
                hole = np.isnan(rgb[..., 0])
                near = np.stack([np.roll(rgb, d, ax) for d, ax in ((1, 0), (-1, 0), (1, 1), (-1, 1))])
                cnt = (~np.isnan(near[..., 0])).sum(0); fill = np.nansum(near, 0) / np.maximum(cnt, 1)[..., None]
                rgb[hole & (cnt > 0)] = fill[hole & (cnt > 0)]
            rgb = np.where(np.isnan(rgb), np.nanmean(rgb, (0, 1)), rgb).clip(0, 1)
            if normal: save(WEB / f"textures/{k}_far_n.webp", rgb, 88, True)
            else:  # 선형 -> sRGB
                save(WEB / f"textures/{k}_far_d.webp", np.dstack([srgb(rgb), np.maximum(al, 2 / 255)]), 85)
        for c in copies: bpy.data.objects.remove(c)
    (WEB / "data/impostors.json").write_text(json.dumps(dict(views=VIEWS, firs=meta)))


def pier():
    dg = bpy.context.evaluated_depsgraph_get(); parts = []
    for src in [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("modular_wooden_pier_section") and o.users_collection]:
        me = bpy.data.meshes.new_from_object(src.evaluated_get(dg)); me.transform(src.matrix_world); parts.append(build("p", *arrays(me)))
    o = decimate(join("pier", parts), 14000)
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(WEB / "models/pier.glb"), use_selection=True, export_image_format="NONE", export_yup=True, export_animations=False)
    print("PIER", len(o.data.polygons), [tuple(round(k, 1) for k in c) for c in (o.bound_box[0], o.bound_box[6])]); bpy.data.objects.remove(o)


# ---------- 조명 굽기 ----------
def bake():
    sc = bpy.context.scene; t = bpy.data.objects["terrain"]; ext = 130
    for name in ("fern", "grass", "flower"): bpy.data.collections[name].hide_render = True  # 낮은 풀은 웹에서 직접 그린다
    bpy.data.objects["water"].hide_render = True
    m = bpy.data.materials.new("bake"); m.use_nodes = True; N, L = m.node_tree.nodes, m.node_tree.links; N.clear()
    out, d, im = N.new("ShaderNodeOutputMaterial"), N.new("ShaderNodeBsdfDiffuse"), N.new("ShaderNodeTexImage")
    d.inputs[0].default_value = (.12, .10, .05, 1); L.new(d.outputs[0], out.inputs[0]); N.active = im
    t.data.materials[0] = m
    v = np.empty(len(t.data.vertices) * 3, "f4"); t.data.vertices.foreach_get("co", v)
    li = np.empty(len(t.data.loops), "i4"); t.data.loops.foreach_get("vertex_index", li)
    uv = t.data.uv_layers.new(name="bake"); uv.data.foreach_set("uv", ((v.reshape(-1, 3)[li, :2] + ext) / (2 * ext)).ravel()); t.data.uv_layers.active = uv
    bpy.ops.object.select_all(action="DESELECT"); t.select_set(True); bpy.context.view_layer.objects.active = t
    sun = bpy.data.objects["sun"]; bgs = [n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND"]; keep = [b.inputs[1].default_value for b in bgs]
    sc.cycles.use_adaptive_sampling = False

    def run(size, samples, passes, sun_on, sky_on):
        im.image = bpy.data.images.new("b", size, size, float_buffer=True); im.image.colorspace_settings.name = "Non-Color"
        sun.hide_render = not sun_on; sc.cycles.samples = samples
        for b, k in zip(bgs, keep): b.inputs[1].default_value = k if sky_on else 0
        bpy.ops.object.bake(type="DIFFUSE", pass_filter=passes, margin=2, use_clear=True)
        a = pixels(im.image)[..., :3].copy(); bpy.data.images.remove(im.image); print("BAKED", size, a.mean((0, 1)), a.max())
        return a

    def blur(a, k):
        for ax in (0, 1):
            p = np.pad(a, [(k, k) if i == ax else (0, 0) for i in range(3)], "edge"); c = np.cumsum(p, ax, "f8")
            c = np.concatenate([np.zeros_like(np.take(c, [0], ax)), c], ax); n = a.shape[ax]
            a = (np.take(c, range(2 * k + 1, 2 * k + 1 + n), ax) - np.take(c, range(n), ax)) / (2 * k + 1)
        return a

    H = np.fromfile(WEB / "data/height.bin", "<f4").reshape(ext * 4 + 1, -1); gy, gx = np.gradient(H, .5)
    S = np.array(sun.matrix_world.to_3x3().col[2]); nl = ((-gx * S[0] - gy * S[1] + S[2]) / np.sqrt(gx**2 + gy**2 + 1))
    size = 3072; direct = run(size, 6, {"DIRECT"}, True, False)
    q = (np.arange(size) + .5) / size * (H.shape[0] - 1); i = np.minimum(q.astype(int), H.shape[0] - 2); f = q - i
    row = nl[i] * (1 - f)[:, None] + nl[i + 1] * f[:, None]; NL = row[:, i] * (1 - f) + row[:, i + 1] * f
    lamp = np.array(sun.data.color) * sun.data.energy / np.pi
    vis = np.where(NL > .06, direct[..., 0] / lamp[0] / np.maximum(NL, .06), 0).clip(0, 1)
    save(WEB / "data/sun.webp", vis[..., None].repeat(3, 2), 80, True)
    amb = blur(run(512, 24, {"DIRECT", "INDIRECT"}, False, True) + run(512, 24, {"INDIRECT"}, True, False), 1)
    top = float(np.percentile(amb, 99.8)); save(WEB / "data/ambient.webp", np.sqrt((amb / top).clip(0, 1)), 92, True)
    (WEB / "data/light.json").write_text(json.dumps(dict(sun=lamp.tolist(), ambientScale=top)))
    print("LIGHT", lamp, top, "sunlit", vis.mean())


if __name__ == "__main__":
    if MODE == "bake": pier(); bake()
    else:
        for o in list(bpy.data.objects): bpy.data.objects.remove(o)
        {"textures": textures, "models": models, "impostors": impostors}[MODE]()
