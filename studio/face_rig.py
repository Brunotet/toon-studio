import bpy, bmesh, math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

Z = Vector((0, 0, 1))
KINDS = ('happy', 'sad', 'surprised', 'angry', 'talk', 'ooh')
OPEN = {'talk': 0.024, 'ooh': 0.017, 'surprised': 0.021, 'happy': 0.007, 'angry': 0.008, 'sad': 0.0}
LIFT = {'talk': 0.003, 'ooh': 0.003, 'surprised': 0.004, 'happy': 0.002, 'angry': 0.002, 'sad': 0.0}
W_HALF = 0.026

def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)

def build(lib, arm, body, eyes, F, S, head_name):
    shader, log, upd = lib['shader'], lib['log'], lib['upd']
    W = [eyes.matrix_world @ v.co for v in eyes.data.vertices]
    em = sum(W, Vector((0, 0, 0))) / len(W)
    mw = body.matrix_world.copy()
    inv = mw.inverted()
    tree = BVHTree.FromPolygons([mw @ v.co for v in body.data.vertices], [list(p.vertices) for p in body.data.polygons])
    def depth(x, dz):
        base = Vector((em.x, em.y, em.z - dz))
        hit = tree.ray_cast(base + S * x + F * 0.5, -F)[0]
        return None if hit is None else (hit - base).dot(F)
    prof = [(d, depth(0.004, d / 1000.0)) for d in range(20, 141, 3)]
    prof = [(d, v) for d, v in prof if v is not None]
    log('PROFILE', ' '.join('%d:%d' % (d, round(v * 1000)) for d, v in prof))
    mins = [prof[i][0] for i in range(1, len(prof) - 1) if 50 <= prof[i][0] <= 98 and prof[i][1] <= prof[i - 1][1] and prof[i][1] <= prof[i + 1][1]]
    lip_d = (min(mins, key=lambda d: abs(d - 70)) if mins else 70) / 1000.0
    log('LIP LINE mm below eyes', round(lip_d * 1000), 'candidates', mins)
    w = W_HALF
    me = body.data
    bm = bmesh.new()
    bm.from_mesh(me)
    pn = (mw.to_3x3().transposed() @ Z).normalized()
    def near(f):
        c = mw @ f.calc_center_median()
        return abs((c - em).dot(S)) < w * 1.4 and lip_d - 0.028 < em.z - c.z < lip_d + 0.028 and (c - em).dot(F) > -0.035
    def cut(dz):
        faces = [f for f in bm.faces if near(f)]
        geom = set(faces)
        for f in faces:
            geom.update(f.edges)
            geom.update(f.verts)
        co = inv @ Vector((em.x, em.y, em.z - dz))
        return bmesh.ops.bisect_plane(bm, geom=list(geom), plane_co=co, plane_no=pn, dist=0.0001)
    cut(lip_d - 0.0065)
    cut(lip_d + 0.0065)
    res = cut(lip_d)
    slit = [e for e in res['geom_cut'] if isinstance(e, bmesh.types.BMEdge) and all(abs((mw @ v.co - em).dot(S)) < w and (mw @ v.co - em).dot(F) > -0.035 for v in e.verts)]
    log('SLIT edges', len(slit))
    bmesh.ops.split_edges(bm, edges=slit)
    bm.to_mesh(me)
    bm.free()
    me.update()
    me.use_auto_smooth = False
    for p in me.polygons:
        p.use_smooth = True
    P = [mw @ v.co for v in me.vertices]
    users = {}
    for p in me.polygons:
        c = mw @ p.center
        for i in p.vertices:
            users.setdefault(i, []).append(c.z)
    upper, lower = set(), set()
    for i, p in enumerate(P):
        if abs((em.z - p.z) - lip_d) < 0.0008 and abs((p - em).dot(S)) < w * 1.02 and (p - em).dot(F) > -0.035 and i in users:
            (upper if sum(users[i]) / len(users[i]) > p.z else lower).add(i)
    log('SLIT verts upper', len(upper), 'lower', len(lower))
    names = [g.name for g in body.vertex_groups]
    dom = [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in me.vertices]
    rot = mw.to_3x3().normalized()
    face_polys, lip_polys = [], []
    for p in me.polygons:
        if p.material_index != 0 or dom[p.vertices[0]] != head_name:
            continue
        c = mw @ p.center
        if abs((c - em).dot(S)) < w * 1.03 and abs((em.z - c.z) - lip_d) < 0.0063 and (c - em).dot(F) > -0.02:
            lip_polys.append(p.index)
        elif (rot @ p.normal).dot(F) > 0.05:
            face_polys.append(p.index)
    clear = bpy.data.materials.new('clear')
    clear.use_nodes = True
    nt = clear.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    nt.links.new(tr.outputs[0], out.inputs['Surface'])
    skin = me.materials[0]
    lip = shader('lips', (0.36, 0.07, 0.05), 0.12)
    for m in (skin, lip, skin, skin, clear, clear):
        me.materials.append(m)
    for i in face_polys:
        me.polygons[i].material_index = 8
    for i in lip_polys:
        me.polygons[i].material_index = 9
    log('LIP polys', len(lip_polys))
    body.shape_key_add(name='Basis', from_mix=False)
    keys = {}
    for kind in KINDS:
        k = body.shape_key_add(name=kind, from_mix=False)
        A, U = OPEN[kind], LIFT[kind]
        for i, p0 in enumerate(P):
            rel = p0 - em
            x, dz, fr = rel.dot(S), em.z - p0.z, rel.dot(F)
            if not (0.025 < dz < 0.17 and abs(x) < 0.075 and fr > -0.04 and dom[i] == head_name):
                continue
            p = p0.copy()
            onslit = i in upper or i in lower
            ex = max(0.0, 1 - (x / w) ** 2)
            side = max(0.0, min(1.0, 1 - (abs(x) - w * 0.45) / (w * 1.0)))
            if i in lower or (not onslit and dz > lip_d + 0.0008):
                j = (ex if onslit else side) * (1 - smooth((dz - lip_d - 0.045) / 0.03))
                if not onslit and dz < lip_d + 0.008:
                    j = min(j, ex + 0.15)
                p -= Z * A * j
                p -= F * A * j * 0.22
            elif i in upper or (not onslit and dz < lip_d - 0.0008):
                j = ex if onslit else side * (1 - smooth((lip_d - dz) / 0.014))
                p += Z * U * j
            cw = max(0.0, 1 - math.hypot(abs(x) - w * 0.9, dz - lip_d) / 0.022)
            sg = 1 if x > 0 else -1
            if kind == 'happy':
                p += Z * 0.009 * cw + S * sg * 0.004 * cw
            elif kind == 'sad':
                p -= Z * 0.008 * cw
            elif kind == 'angry':
                p -= Z * 0.005 * cw
            if kind in ('ooh', 'surprised'):
                m = max(0.0, 1 - math.hypot(x, dz - lip_d) / (w * 1.6))
                p -= S * x * 0.35 * m
                p += F * 0.004 * m
            k.data[i].co = inv @ p
        keys[kind] = [k]
    ds = [depth(sx * w * 0.8, lip_d + oz) for sx in (-1, -0.5, 0, 0.5, 1) for oz in (-0.004, 0.004, 0.012, 0.022)]
    s0 = min(d for d in ds if d is not None)
    rz = math.atan2(S.y, S.x)
    def part(name, op, col, dz, back, scale):
        op()
        o = bpy.context.object
        o.name = name
        o.data.materials.clear()
        o.data.materials.append(shader(name, col, 1.0, False))
        o.location = Vector((em.x, em.y, em.z - lip_d - dz)) + F * (s0 - back)
        o.rotation_euler = (0, 0, rz)
        o.scale = scale
        upd()
        pb = arm.pose.bones[head_name]
        pm = arm.matrix_world @ pb.matrix @ Matrix.Translation((0, pb.length, 0))
        o.parent = arm
        o.parent_type = 'BONE'
        o.parent_bone = head_name
        o.matrix_parent_inverse = pm.inverted()
        return o
    ball = lambda: bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=1)
    box = lambda: bpy.ops.mesh.primitive_cube_add(size=2)
    part('cavity', ball, (0.012, 0.001, 0.002), 0.009, 0.02, (w * 0.95, 0.012, 0.02))
    part('teeth', box, (0.85, 0.84, 0.78), 0.0035, 0.0085, (w * 0.62, 0.002, 0.0035))
    part('tongue', ball, (0.55, 0.05, 0.16), 0.02, 0.015, (w * 0.55, 0.007, 0.006))
    upd()
    return {'mouth': keys, 'box': (em.copy(), em.z - lip_d, w, 0.022)}

def wrap_make_face(lib, original):
    def make_face(arm, body, eyes, brows, F, S, cfg, head_name):
        before = set(bpy.data.objects)
        face = original(arm, body, eyes, brows, F, S, cfg, head_name)
        for o in [o for o in bpy.data.objects if o not in before]:
            bpy.data.objects.remove(o, do_unlink=True)
        face.update(build(lib, arm, body, eyes, F, S, head_name))
        return face
    return make_face
