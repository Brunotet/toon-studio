import bpy, os, math, json, traceback, time, random
import addon_utils
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

addon_utils.enable('io_scene_fbx', default_set=True)
addon_utils.enable('io_scene_gltf2', default_set=True)

BASE = os.getcwd()
OUT = os.path.join(BASE, 'out', 'engine')
FRAMES = os.path.join(OUT, 'frames')
os.makedirs(FRAMES, exist_ok=True)
FPS = 24
LOG = []
UBC = os.path.join(BASE, 'vendor/characters/ubc')
ROLES = {'hips': 'pelvis', 'pelvis': 'pelvis', 'spine.001': 'spine1', 'spine_01': 'spine1', 'spine.002': 'spine2', 'spine_02': 'spine2', 'spine.003': 'spine3', 'spine_03': 'spine3', 'neck': 'neck', 'neck_01': 'neck', 'head': 'head', 'shoulder': 'clav', 'clavicle': 'clav', 'upper_arm': 'uarm', 'upperarm': 'uarm', 'forearm': 'farm', 'lowerarm': 'farm', 'hand': 'hand', 'thigh': 'thigh', 'shin': 'shin', 'calf': 'shin', 'foot': 'foot', 'toe': 'toe', 'ball': 'toe'}
NEXT = {'clav': 'uarm', 'uarm': 'farm', 'farm': 'hand', 'thigh': 'shin', 'shin': 'foot'}
MOUTHS = ('happy', 'sad', 'surprised', 'angry', 'talk')
BROWS = ('surprised', 'angry', 'sad', 'happy')

def log(*a):
    s = ' '.join(str(x) for x in a)
    LOG.append(s)
    print('PROBE', s, flush=True)

def upd():
    bpy.context.view_layer.update()

def role(name):
    n = name.lower()
    if n.startswith('def-'):
        n = n[4:]
    side = ''
    if n.endswith('.l') or n.endswith('_l'):
        side, n = 'l', n[:-2]
    elif n.endswith('.r') or n.endswith('_r'):
        side, n = 'r', n[:-2]
    r = ROLES.get(n)
    return r + side if r else None

def imported(fn):
    before = set(bpy.data.objects)
    fn()
    upd()
    return [o for o in bpy.data.objects if o not in before]

def fbx(path):
    return imported(lambda: bpy.ops.import_scene.fbx(filepath=path))

def role_map(arm):
    m = {}
    for b in arm.data.bones:
        r = role(b.name)
        if r and r not in m:
            m[r] = b.name
    return m

def rest_head(arm, name):
    return arm.matrix_world @ arm.data.bones[name].head_local

def rest_rot(arm, name):
    return arm.matrix_world.to_quaternion() @ arm.data.bones[name].matrix_local.to_quaternion()

def forward(arm, m):
    v = Vector((0, 0, 0))
    for s in 'lr':
        v += rest_head(arm, m['toe' + s]) - rest_head(arm, m['foot' + s])
    v.z = 0
    return v.normalized()

def shader(name, col, glow, toon=True):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (col[0], col[1], col[2], 1)
    em.inputs['Strength'].default_value = glow
    if not toon:
        nt.links.new(em.outputs[0], out.inputs['Surface'])
        return m
    t = nt.nodes.new('ShaderNodeBsdfToon')
    t.inputs['Color'].default_value = (col[0], col[1], col[2], 1)
    t.inputs['Size'].default_value = 0.75
    t.inputs['Smooth'].default_value = 0.08
    add = nt.nodes.new('ShaderNodeAddShader')
    nt.links.new(t.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs['Surface'])
    return m

def outline_material():
    m = bpy.data.materials.new('outline')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    mix = nt.nodes.new('ShaderNodeMixShader')
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (0.01, 0.007, 0.005, 1)
    lp = nt.nodes.new('ShaderNodeLightPath')
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    inv = nt.nodes.new('ShaderNodeMath')
    inv.operation = 'SUBTRACT'
    inv.inputs[0].default_value = 1.0
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    nt.links.new(geo.outputs['Backfacing'], inv.inputs[1])
    nt.links.new(lp.outputs['Is Camera Ray'], mul.inputs[0])
    nt.links.new(inv.outputs[0], mul.inputs[1])
    nt.links.new(mul.outputs[0], mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    return m

def add_outline(obj, offset):
    mod = obj.modifiers.new('outline', 'SOLIDIFY')
    mod.thickness = 0.0045 / max(1e-6, obj.matrix_world.to_scale().x)
    mod.offset = 1.0
    mod.use_flip_normals = True
    mod.use_rim = False
    mod.material_offset = offset

def slim(body, arm, bulk, belly):
    segs = {'pelvis': 'spine_01', 'spine_01': 'spine_02', 'spine_02': 'spine_03', 'spine_03': 'neck_01'}
    for s in ('_l', '_r'):
        for a, b in (('upperarm', 'lowerarm'), ('lowerarm', 'hand'), ('thigh', 'calf'), ('calf', 'foot')):
            segs[a + s] = b + s
    mw = body.matrix_world
    imw = mw.inverted()
    names = [g.name for g in body.vertex_groups]
    pos = {n: rest_head(arm, n) for n in set(list(segs.keys()) + list(segs.values()))}
    for v in body.data.vertices:
        p = mw @ v.co
        acc = Vector((0, 0, 0))
        tot = 0.0
        for g in v.groups:
            n = names[g.group]
            q = p
            if n in segs:
                a = pos[n]
                ab = pos[segs[n]] - a
                t = max(0.0, min(1.0, (p - a).dot(ab) / max(1e-9, ab.length_squared)))
                c = a + ab * t
                f = bulk * (belly if n in ('spine_01', 'spine_02') else 1.0)
                q = c + (p - c) * f
            acc += q * g.weight
            tot += g.weight
        if tot > 0:
            v.co = imw @ (acc / tot)

def make_face(arm, body, eyes, brows, F, S, cfg, head_name):
    face = {}
    mw = eyes.matrix_world
    imw = mw.inverted()
    W = [mw @ v.co for v in eyes.data.vertices]
    mid = sum(W, Vector((0, 0, 0))) / len(W)
    sides = {1: [], -1: []}
    for i, p in enumerate(W):
        sides[1 if (p - mid).dot(S) > 0 else -1].append(i)
    centers = {s: sum((W[i] for i in idx), Vector((0, 0, 0))) / len(idx) for s, idx in sides.items()}
    rad = {s: max(abs(W[i].z - centers[s].z) for i in idx) for s, idx in sides.items()}
    eyes.data.materials.clear()
    eyes.data.materials.append(shader('white', (0.75, 0.75, 0.72), 0.45))
    eyes.data.materials.append(shader('iris', (0.012, 0.008, 0.006), 1.0, False))
    for poly in eyes.data.polygons:
        c = mw @ poly.center
        s = 1 if (c - mid).dot(S) > 0 else -1
        d = c - centers[s]
        dark = d.dot(F) > 0 and abs(d.dot(S)) < rad[s] * 0.55 and abs(d.z) < rad[s] * 0.55
        poly.material_index = 1 if dark else 0
    eyes.shape_key_add(name='Basis', from_mix=False)
    blink = eyes.shape_key_add(name='blink', from_mix=False)
    wide = eyes.shape_key_add(name='wide', from_mix=False)
    for s, idx in sides.items():
        c0 = centers[s]
        for i in idx:
            p = W[i]
            blink.data[i].co = imw @ Vector((p.x, p.y, c0.z + (p.z - c0.z) * 0.1))
            wide.data[i].co = imw @ (c0 + (p - c0) * 1.18)
    face['blink'], face['wide'] = blink, wide
    bw = brows.matrix_world
    bi = bw.inverted()
    B = [bw @ v.co for v in brows.data.vertices]
    d = [abs((p - mid).dot(S)) for p in B]
    lo, hi = min(d), max(d)
    inner = [(hi - x) / max(1e-6, hi - lo) for x in d]
    brows.data.materials.clear()
    brows.data.materials.append(shader('brow', [c * 0.6 for c in cfg['hair_color']], 0.6))
    brows.shape_key_add(name='Basis', from_mix=False)
    moves = {'surprised': lambda t: 0.017, 'angry': lambda t: -0.016 * t + 0.007 * (1 - t), 'sad': lambda t: 0.017 * t - 0.006 * (1 - t), 'happy': lambda t: 0.007}
    face['brows'] = {}
    for kind in BROWS:
        k = brows.shape_key_add(name=kind, from_mix=False)
        for i, p in enumerate(B):
            k.data[i].co = bi @ (p + Vector((0, 0, moves[kind](inner[i]))) + F * 0.003)
        face['brows'][kind] = k
    names = [g.name for g in body.vertex_groups]
    BW = [body.matrix_world @ v.co for v in body.data.vertices]
    eye_mid = (centers[1] + centers[-1]) / 2
    sep = (centers[1] - centers[-1]).length
    cand = []
    for i, v in enumerate(body.data.vertices):
        if v.groups and names[max(v.groups, key=lambda g: g.weight).group] == head_name:
            q = BW[i] - eye_mid
            if abs(q.dot(S)) < 0.015 and q.dot(F) > -0.035:
                cand.append(BW[i].z)
    chin = max(min(cand) if cand else eye_mid.z - 0.12, eye_mid.z - 0.15)
    mz = eye_mid.z - 0.66 * (eye_mid.z - chin)
    log('FACE eye separation cm', round(sep * 100, 1), 'mouth below eyes cm', round((eye_mid.z - mz) * 100, 1))
    tree = BVHTree.FromPolygons(BW, [list(p.vertices) for p in body.data.polygons])
    def surf(x, z):
        origin = Vector((eye_mid.x, eye_mid.y, z)) + S * x + F * 0.5
        hit = tree.ray_cast(origin, -F)[0]
        if hit:
            return hit + F * 0.006
        return Vector((eye_mid.x, eye_mid.y, z)) + S * x + F * 0.09
    w0 = sep * 0.44
    u = w0 * 0.75
    def shape(kind, x):
        e = math.sqrt(max(0.0, 1 - x * x))
        if kind == 'happy':
            c = 0.75 * x * x - 0.2
            return c + 0.12 * e, c - 0.75 * e, 1.25
        if kind == 'sad':
            c = -0.75 * x * x + 0.3
            return c + 0.16 * e, c - 0.12 * e, 0.95
        if kind == 'surprised':
            return 0.8 * e, -0.95 * e, 0.55
        if kind == 'angry':
            c = -0.4 * x * x
            return c + 0.3 * e, c - 0.35 * e, 1.05
        if kind == 'talk':
            return 0.3 * e, -1.05 * e, 0.8
        return 0.1 * e + 0.04, -0.1 * e - 0.04, 1.0
    N = 13
    def coords(kind):
        pts = []
        for i in range(N):
            x = -1 + 2.0 * i / (N - 1)
            top, bot, wf = shape(kind, x)
            pts.append(surf(x * w0 * wf, mz + top * u))
            pts.append(surf(x * w0 * wf, mz + bot * u))
        return pts
    me = bpy.data.meshes.new('mouth')
    me.from_pydata(coords('neutral'), [], [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(N - 1)])
    mouth = bpy.data.objects.new('mouth', me)
    bpy.context.scene.collection.objects.link(mouth)
    me.materials.append(shader('mouth', (0.09, 0.008, 0.01), 1.0, False))
    mouth.shape_key_add(name='Basis', from_mix=False)
    face['mouth'] = {}
    for kind in MOUTHS:
        k = mouth.shape_key_add(name=kind, from_mix=False)
        for i, p in enumerate(coords(kind)):
            k.data[i].co = p
        face['mouth'][kind] = k
    upd()
    pb = arm.pose.bones[head_name]
    parent_mat = arm.matrix_world @ pb.matrix @ Matrix.Translation((0, pb.length, 0))
    mouth.parent = arm
    mouth.parent_type = 'BONE'
    mouth.parent_bone = head_name
    mouth.matrix_parent_inverse = parent_mat.inverted()
    upd()
    return face

def add_hair(arm, name, col, om):
    objs = fbx(os.path.join(UBC, 'Hair_' + name + '.fbx'))
    mat = shader('hair' + name, col, 0.12)
    for m in [o for o in objs if o.type == 'MESH']:
        mw = m.matrix_world.copy()
        for mod in m.modifiers:
            if mod.type == 'ARMATURE':
                mod.object = arm
        m.parent = arm
        m.matrix_world = mw
        m.data.materials.clear()
        m.data.materials.append(mat)
        m.data.materials.append(om)
        for p in m.data.polygons:
            p.material_index = 0
        upd()
        add_outline(m, 1)
    for o in objs:
        if o.type != 'MESH':
            bpy.data.objects.remove(o, do_unlink=True)
    upd()

def make_character(cfg, om):
    objs = fbx(os.path.join(UBC, 'Superhero_Male_FullBody.fbx'))
    arm = [o for o in objs if o.type == 'ARMATURE'][0]
    meshes = [o for o in objs if o.type == 'MESH']
    arm.animation_data_clear()
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    upd()
    rm = role_map(arm)
    F = forward(arm, rm)
    S = Vector((-F.y, F.x, 0))
    eyes = [m for m in meshes if 'eyes' in m.name.lower()][0]
    brows = [m for m in meshes if 'brow' in m.name.lower()][0]
    body = [m for m in meshes if m not in (eyes, brows)][0]
    slim(body, arm, cfg.get('bulk', 1.0), cfg.get('belly', 1.0))
    z0 = min((m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices)
    body.data.materials.clear()
    for key in ('skin', 'shirt', 'trousers', 'boots'):
        body.data.materials.append(shader(cfg['id'] + key, cfg[key], 0.1))
    for i in range(4):
        body.data.materials.append(om)
    names = [g.name.lower() for g in body.vertex_groups]
    zone = []
    for v in body.data.vertices:
        z = 1
        if v.groups:
            n = names[max(v.groups, key=lambda g: g.weight).group]
            if any(t in n for t in ('head', 'neck', 'hand', 'index', 'middle', 'ring', 'pinky', 'thumb')):
                z = 0
            elif 'foot' in n or 'ball' in n:
                z = 3
            elif 'pelvis' in n or 'thigh' in n or 'calf' in n:
                z = 2
        zone.append(z)
    for p in body.data.polygons:
        p.material_index = zone[p.vertices[0]]
    add_outline(body, 4)
    face = make_face(arm, body, eyes, brows, F, S, cfg, rm['head'])
    add_hair(arm, cfg.get('hair', 'SimpleParted'), cfg['hair_color'], om)
    if cfg.get('beard'):
        add_hair(arm, 'Beard', cfg['hair_color'], om)
    ch = {'cfg': cfg, 'id': cfg['id'], 'arm': arm, 'rm': rm, 'F': F, 'S': S, 'face': face, 'z0': z0}
    ch['head'] = {r: rest_head(arm, n) for r, n in rm.items()}
    ch['rest'] = {r: rest_rot(arm, n) for r, n in rm.items()}
    ch['tq_inv'] = arm.matrix_world.to_quaternion().inverted()
    ch['to_arm'] = arm.matrix_world.to_3x3().inverted()
    root = bpy.data.objects.new('root_' + cfg['id'], None)
    bpy.context.scene.collection.objects.link(root)
    upd()
    mw = arm.matrix_world.copy()
    arm.parent = root
    arm.matrix_world = mw
    upd()
    h = cfg.get('height', 1.0)
    root.scale = (h, h, h)
    root.location = (0, 0, -z0 * h)
    hs = cfg.get('head', 1.0)
    arm.pose.bones[rm['head']].scale = (hs, hs, hs)
    upd()
    ch['root'] = root
    return ch

def make_sets(F, S):
    sc = bpy.context.scene
    rnd = random.Random(7)
    def prim(op, mat):
        op()
        o = bpy.context.object
        me = o.data
        me.materials.clear()
        me.materials.append(mat)
        bpy.data.objects.remove(o, do_unlink=True)
        return me
    def place(me, loc, scale, rz=0.0):
        o = bpy.data.objects.new('set', me)
        sc.collection.objects.link(o)
        o.location = loc
        o.scale = scale
        o.rotation_euler = (0, 0, rz)
        return o
    cube = lambda m: prim(lambda: bpy.ops.mesh.primitive_cube_add(size=2), m)
    cone = lambda m: prim(lambda: bpy.ops.mesh.primitive_cone_add(vertices=9, radius1=1, depth=2), m)
    cyl = lambda m: prim(lambda: bpy.ops.mesh.primitive_cylinder_add(vertices=14, radius=1, depth=2), m)
    ico = lambda m: prim(lambda: bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1), m)
    plane = lambda m: prim(lambda: bpy.ops.mesh.primitive_plane_add(size=2), m)
    Z = lambda z: Vector((0, 0, z))
    rz = math.atan2(S.y, S.x)
    ground = plane(shader('ground', (0.11, 0.27, 0.05), 0.12))
    place(ground, Vector((0, 0, 0)), (70, 70, 1))
    trunk = cyl(shader('trunk', (0.12, 0.06, 0.025), 0.08))
    leaf = cone(shader('leaf', (0.025, 0.14, 0.05), 0.15))
    leaf2 = cone(shader('leaf2', (0.08, 0.22, 0.05), 0.15))
    grass = cone(shader('grass', (0.18, 0.4, 0.07), 0.2))
    rock = ico(shader('rock', (0.2, 0.2, 0.19), 0.08))
    mtn = cone(shader('mtn', (0.09, 0.13, 0.22), 0.35))
    snow = cone(shader('snow', (0.8, 0.83, 0.9), 0.35))
    flower = ico(shader('flower', (0.05, 0.12, 0.9), 0.8))
    for i in range(70):
        side = rnd.choice((-1, 1))
        p = -F * rnd.uniform(4, 30) + S * side * rnd.uniform(1.8, 15)
        h = rnd.uniform(0.9, 1.7)
        place(trunk, p + Z(0.5 * h), (0.11 * h, 0.11 * h, 0.5 * h))
        place(rnd.choice((leaf, leaf2)), p + Z(1.7 * h), (0.75 * h, 0.75 * h, 1.05 * h))
    for i in range(450):
        p = F * rnd.uniform(-9, 9) + S * rnd.uniform(-7, 7)
        place(grass, p + Z(0.04), (0.018, 0.018, rnd.uniform(0.04, 0.11)), rnd.random() * 6)
    for i in range(40):
        p = F * rnd.uniform(-7, 3) + S * rnd.uniform(-5, 5)
        place(flower, p + Z(0.08), (0.025, 0.025, 0.02))
    for i in range(18):
        p = -F * rnd.uniform(1.5, 12) + S * rnd.choice((-1, 1)) * rnd.uniform(1.5, 8)
        s = rnd.uniform(0.12, 0.45)
        place(rock, p + Z(s * 0.3), (s, s * 0.8, s * 0.6), rnd.random() * 6)
    for i in range(9):
        p = -F * rnd.uniform(40, 55) + S * (i - 4) * 10
        h = rnd.uniform(6, 13)
        place(mtn, p + Z(h), (h * 1.15, h * 1.15, h))
        place(snow, p + Z(1.72 * h), (h * 0.35, h * 0.35, h * 0.3))
    H0 = S * 200
    floor = plane(shader('floor', (0.09, 0.055, 0.045), 0.08))
    place(floor, H0 + Z(0.001), (12, 12, 1), rz)
    wall = cube(shader('wall', (0.08, 0.05, 0.07), 0.12))
    place(wall, H0 - F * 6 + Z(4), (11, 0.2, 4), rz)
    place(wall, H0 + S * 8 + Z(4), (0.2, 9, 4), rz)
    place(wall, H0 - S * 8 + Z(4), (0.2, 9, 4), rz)
    pillar = cyl(shader('pillar', (0.25, 0.18, 0.13), 0.1))
    flame = cone(shader('flame', (1.0, 0.38, 0.03), 6.0, False))
    for x in (-5.0, -2.4, 2.4, 5.0):
        place(pillar, H0 - F * 3.8 + S * x + Z(2.4), (0.28, 0.28, 2.4))
        place(flame, H0 - F * 3.4 + S * x + Z(1.9), (0.07, 0.07, 0.14))
    gold = cone(shader('goldpile', (0.75, 0.42, 0.03), 0.22))
    coin = cyl(shader('coin', (1.0, 0.65, 0.08), 0.35))
    gems = [ico(shader('gem' + str(i), c, 1.4)) for i, c in enumerate([(0.9, 0.03, 0.08), (0.05, 0.75, 0.2), (0.05, 0.25, 0.95)])]
    for x, y, s in ((-3.2, 2.6, 1.0), (-1.4, 3.4, 0.8), (1.6, 3.0, 0.9), (3.4, 2.2, 1.1), (0.0, 4.6, 1.4), (-2.6, 0.8, 0.6), (2.7, 0.4, 0.6)):
        c = H0 - F * y + S * x
        place(gold, c + Z(0.28 * s), (0.75 * s, 0.75 * s, 0.28 * s))
        for i in range(70):
            a = rnd.random() * 6.28
            r = rnd.random() * 0.9 * s
            z = max(0.01, 0.56 * s * (1 - r / (0.8 * s)))
            o = place(coin, c + S * math.cos(a) * r + F * math.sin(a) * r + Z(z), (0.06, 0.06, 0.007))
            o.rotation_euler = (rnd.uniform(-0.6, 0.6), rnd.uniform(-0.6, 0.6), 0)
        for i in range(5):
            place(rnd.choice(gems), c + S * rnd.uniform(-0.4, 0.4) * s + F * rnd.uniform(0.1, 0.6) * s + Z(0.2 * s), (0.05, 0.05, 0.065))
    for x in (-2.5, 2.5):
        lt = bpy.data.lights.new('torch', 'POINT')
        lt.energy = 90
        lt.color = (1.0, 0.55, 0.2)
        o = bpy.data.objects.new('torch', lt)
        sc.collection.objects.link(o)
        o.location = H0 - F * 1.5 + S * x + Z(2.4)
    return {'meadow': Vector((0, 0, 0)), 'hall': H0}

def main():
    sc = bpy.context.scene
    sc.render.fps = FPS
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    spec = json.load(open(os.path.join(BASE, 'shots', 'engine_spec.json')))
    tpath = os.path.join(OUT, 'timing.json')
    if os.path.exists(tpath):
        timing = json.load(open(tpath))
    else:
        log('NO VOICE timing, using silent timing')
        timing = {'beats': [], 'total': 0, 'mouth': []}
        for b in spec['beats']:
            timing['beats'].append({'start': timing['total'] + 1, 'frames': 72})
            timing['total'] += 72
            timing['mouth'] += [abs(math.sin(i * 0.9)) * 0.8 for i in range(72)]
    beats = []
    for b, t in zip(spec['beats'], timing['beats']):
        d = dict(b)
        d.update(t)
        beats.append(d)
    total = timing['total']
    om = outline_material()
    chars = [make_character(c, om) for c in spec['characters']]
    F, S = chars[0]['F'], chars[0]['S']
    log('CHARACTERS', ' '.join(c['id'] for c in chars), 'total frames', total)

    sobjs = imported(lambda: bpy.ops.import_scene.gltf(filepath=os.path.join(BASE, 'vendor/animations/ual1/AnimationLibrary_Godot_Standard.glb')))
    src = [o for o in sobjs if o.type == 'ARMATURE'][0]
    for o in sobjs:
        if o.type == 'MESH':
            o.hide_render = True
    if src.animation_data:
        for tr in list(src.animation_data.nla_tracks):
            src.animation_data.nla_tracks.remove(tr)
    else:
        src.animation_data_create()
    upd()
    sm = role_map(src)
    fs = forward(src, sm)
    st = src
    while st.parent:
        st = st.parent
    st.matrix_world = Matrix.Rotation(math.atan2(F.y, F.x) - math.atan2(fs.y, fs.x), 4, 'Z') @ st.matrix_world
    upd()
    shared = sorted(r for r in chars[0]['rm'] if r in sm)
    src_q = {r: rest_rot(src, sm[r]) for r in shared}
    src_pelvis = rest_head(src, sm['pelvis'])
    def leg(heads):
        return (heads['pelvis'] - heads['footl']).z
    src_leg = leg({r: rest_head(src, sm[r]) for r in ('pelvis', 'footl')})
    clips = {}
    for key, name in (('walk', 'Walk_Loop_Rig'), ('idle', 'Idle_Loop_Rig'), ('talk', 'Idle_Talking_Loop_Rig')):
        act = bpy.data.actions[name]
        src.animation_data.action = act
        a, b = act.frame_range
        frames = []
        for i in range(max(1, int(b - a))):
            sc.frame_set(int(a) + i)
            upd()
            sq = src.matrix_world.to_quaternion()
            frames.append({r: (sq @ src.pose.bones[sm[r]].matrix.to_quaternion(), src.matrix_world @ src.pose.bones[sm[r]].head) for r in shared})
        clips[key] = frames

    def beat_of(f):
        for i, b in enumerate(beats):
            if b['start'] <= f < b['start'] + b['frames']:
                return i
        return len(beats) - 1

    def action_of(cid, i):
        b = beats[i]
        if b['who'] == cid:
            a = b['action']
            return 'talk' if a == 'idle' and b['speaker'] == cid else a
        return 'talk' if b['speaker'] == cid else 'idle'

    def emotion_of(cid, i):
        b = beats[i]
        if b['who'] == cid or b['speaker'] == cid:
            return b['emotion']
        return b['emotion'] if b['emotion'] in ('surprised', 'happy') else 'neutral'

    clip_for = {'walk': 'walk', 'turn_around': 'walk', 'talk': 'talk', 'idle': 'idle', 'look_around': 'idle'}

    def rots_for(ch, data):
        rots = {}
        for r in shared:
            if r.startswith('hand'):
                continue
            base_r, side = r, ''
            if r[-1] in 'lr' and r[:-1] in ('clav', 'uarm', 'farm', 'thigh', 'shin', 'foot', 'toe'):
                base_r, side = r[:-1], r[-1]
            nxt = NEXT.get(base_r)
            if nxt and nxt + side in data:
                ds = data[nxt + side][1] - data[r][1]
                dt = ch['head'][nxt + side] - ch['head'][r]
                rots[r] = dt.rotation_difference(ds) @ ch['rest'][r]
            else:
                rots[r] = data[r][0] @ src_q[r].inverted() @ ch['rest'][r]
        off = (data['pelvis'][1] - src_pelvis) * (leg(ch['head']) / src_leg)
        return rots, off

    for ch in chars:
        arm = ch['arm']
        order = sorted(arm.data.bones, key=lambda b: len(b.parent_recursive))
        inv = {v: r for r, v in ch['rm'].items() if r in sm and not r.startswith('hand')}
        hunch = math.radians(ch['cfg'].get('hunch', 0))
        prev = {}
        for f in range(1, total + 1):
            i = beat_of(f)
            b = beats[i]
            cid = ch['id']
            data = clips[clip_for.get(action_of(cid, i), 'idle')]
            rots, off = rots_for(ch, data[(f - 1) % len(data)])
            since = f - b['start']
            if i > 0 and since < 8:
                old = clips[clip_for.get(action_of(cid, i - 1), 'idle')]
                ro, oo = rots_for(ch, old[(f - 1) % len(old)])
                w = since / 8.0
                rots = {r: ro[r].slerp(rots[r], w) for r in rots}
                off = oo.lerp(off, w)
            if action_of(cid, i) == 'look_around':
                yaw = math.radians(60) * math.sin(2 * math.pi * since / b['frames'])
                for r, amt in (('spine3', 0.15), ('neck', 0.5), ('head', 1.0)):
                    rots[r] = Matrix.Rotation(yaw * amt, 3, 'Z').to_quaternion() @ rots[r]
            nod = 0.0
            if b['speaker'] == cid:
                nod = 0.09 * math.sin(f * 0.33) * timing['mouth'][f - 1]
            for r, amt in (('spine2', 0.5), ('spine3', 1.0), ('neck', 0.6), ('head', 0.12)):
                ang = hunch * amt + (nod if r == 'head' else 0.0)
                rots[r] = Matrix.Rotation(ang, 3, S).to_quaternion() @ rots[r]
            sc.frame_set(f)
            pose = {}
            for bone in order:
                rest = bone.matrix_local
                if bone.parent:
                    local_rest = bone.parent.matrix_local.inverted() @ rest
                    parent_pose = pose[bone.parent.name]
                else:
                    local_rest = rest.copy()
                    parent_pose = Matrix.Identity(4)
                chain = parent_pose @ local_rest
                r = inv.get(bone.name)
                if r not in rots:
                    pose[bone.name] = chain
                    continue
                loc = chain.to_translation()
                if r == 'pelvis':
                    loc = rest.to_translation() + ch['to_arm'] @ off
                M = Matrix.LocRotScale(loc, ch['tq_inv'] @ rots[r], chain.to_scale())
                pose[bone.name] = M
                bl, bq, bs = (local_rest.inverted() @ parent_pose.inverted() @ M).decompose()
                if bone.name in prev:
                    bq.make_compatible(prev[bone.name])
                prev[bone.name] = bq.copy()
                pb = arm.pose.bones[bone.name]
                pb.rotation_mode = 'QUATERNION'
                pb.rotation_quaternion = bq
                pb.keyframe_insert('rotation_quaternion', frame=f)
                if r == 'pelvis':
                    pb.location = bl
                    pb.keyframe_insert('location', frame=f)
        log('BAKED', ch['id'])

    pts = {c['id']: [] for c in chars}
    for f in range(1, total + 1):
        sc.frame_set(f)
        upd()
        for ch in chars:
            arm, rm = ch['arm'], ch['rm']
            mw = arm.matrix_world
            pts[ch['id']].append({k: (mw @ arm.pose.bones[rm[k]].head) for k in ('toel', 'toer', 'head')})

    origins = make_sets(F, S)
    byid = {c['id']: c for c in chars}

    def wrap(a):
        return (a + math.pi) % (2 * math.pi) - math.pi

    def yaw_to(d):
        return wrap(math.atan2(d.y, d.x) - math.atan2(F.y, F.x))

    def world(ch, f, key):
        p = pts[ch['id']][f - 1][key]
        flat = Matrix.Rotation(ch['yaw'], 3, 'Z') @ p
        return ch['loc'] + flat

    for n, ch in enumerate(chars):
        ch['loc'] = S * (-0.7 + 1.4 * n)
        ch['yaw'] = 0.0

    cam = bpy.data.cameras.new('cam')
    cam.lens = 60
    cam.clip_start = 0.05
    cam.clip_end = 400
    co = bpy.data.objects.new('cam', cam)
    sc.collection.objects.link(co)
    sc.camera = co
    aim = bpy.data.objects.new('aim', None)
    sc.collection.objects.link(aim)
    con = co.constraints.new('TRACK_TO')
    con.target = aim
    con.track_axis = 'TRACK_NEGATIVE_Z'
    con.up_axis = 'UP_Y'
    camdir = F.copy()
    for f in range(1, total + 1):
        i = beat_of(f)
        b = beats[i]
        p = (f - b['start']) / float(b['frames'])
        actor = byid[b['who']]
        cut = f == b['start']
        origin = origins.get(b.get('setting'), Vector((0, 0, 0)))
        if cut:
            side = -1 if b['who'] == chars[0]['id'] else 1
            actor['loc'] = origin + S * side * 0.65
            if b['action'] == 'walk':
                actor['loc'] = origin - F * 2.2 + S * side * 0.4
            for ch in chars:
                if ch is not actor:
                    ch['loc'] = origin - S * side * 0.7 - F * (1.5 if b['action'] == 'walk' else 0.1)
        for ch in chars:
            act = action_of(ch['id'], i)
            others = [c for c in chars if c is not ch]
            prev_yaw = ch['yaw']
            if act == 'walk':
                target = 0.0
            elif others:
                d = others[0]['loc'] - ch['loc']
                d.z = 0
                target = yaw_to(d.normalized() + F * 1.1)
            else:
                target = 0.0
            if cut:
                ch['yaw'] = target
                ch['base'] = target
                prev_yaw = target
            if act == 'turn_around':
                x = min(1.0, max(0.0, (p - 0.1) / 0.8))
                ch['yaw'] = ch['base'] + 2 * math.pi * x * x * (3 - 2 * x)
            elif not cut:
                ch['yaw'] = ch['yaw'] + max(-0.07, min(0.07, wrap(target - ch['yaw'])))
            if act in ('walk', 'turn_around') and f > 1 and not cut:
                P = pts[ch['id']]
                k = 'toel' if P[f - 2]['toel'].z + P[f - 1]['toel'].z < P[f - 2]['toer'].z + P[f - 1]['toer'].z else 'toer'
                d = Matrix.Rotation(prev_yaw, 3, 'Z') @ P[f - 2][k] - Matrix.Rotation(ch['yaw'], 3, 'Z') @ P[f - 1][k]
                d.z = 0
                ch['loc'] = ch['loc'] + d
            h = ch['cfg'].get('height', 1.0)
            ch['root'].location = (ch['loc'].x, ch['loc'].y, -ch['z0'] * h)
            ch['root'].rotation_euler = (0, 0, ch['yaw'])
            ch['root'].keyframe_insert('location', frame=f)
            ch['root'].keyframe_insert('rotation_euler', frame=f)
        h = actor['cfg'].get('height', 1.0)
        hs = actor['cfg'].get('head', 1.0)
        head = world(actor, f, 'head')
        shot = b.get('camera', 'medium')
        if cut:
            facing = Matrix.Rotation(actor['yaw'], 3, 'Z') @ F
            camdir = (facing * 0.9 + F).normalized()
            if shot == 'wide':
                camdir = (F + S * (0.35 if i % 2 else -0.3)).normalized()
        if shot == 'close':
            target = head + Vector((0, 0, 0.075 * h * hs))
            dist, lift = 1.15 * h * hs, 0.03
        elif shot == 'medium':
            target = head - Vector((0, 0, 0.22 * h))
            dist, lift = 2.3 * h, 0.2
        else:
            mid = (chars[0]['loc'] + chars[-1]['loc']) / 2
            if b['action'] == 'walk':
                mid = actor['loc']
            target = Vector((mid.x, mid.y, 0.95))
            dist, lift = 6.4, 0.75
        dist = dist * (1.07 - 0.13 * p)
        aim.location = target
        aim.keyframe_insert('location', frame=f)
        co.location = target + camdir * dist + Vector((0, 0, lift))
        co.keyframe_insert('location', frame=f)

    for n, ch in enumerate(chars):
        cid = ch['id']
        face = ch['face']
        weights = {k: 0.0 for k in ('happy', 'sad', 'surprised', 'angry')}
        for f in range(1, total + 1):
            i = beat_of(f)
            b = beats[i]
            emo = emotion_of(cid, i)
            for k in weights:
                goal = 1.0 if k == emo else 0.0
                if f == b['start']:
                    weights[k] = goal
                else:
                    weights[k] += max(-0.2, min(0.2, goal - weights[k]))
            talk = timing['mouth'][f - 1] if b['speaker'] == cid else 0.0
            for kind, key in face['mouth'].items():
                key.value = talk if kind == 'talk' else weights[kind] * (1.0 - 0.6 * talk)
                key.keyframe_insert('value', frame=f)
            for kind, key in face['brows'].items():
                key.value = weights[kind]
                key.keyframe_insert('value', frame=f)
            face['blink'].value = 1.0 if (f + n * 29) % 66 < 4 else 0.0
            face['blink'].keyframe_insert('value', frame=f)
            face['wide'].value = weights['surprised']
            face['wide'].keyframe_insert('value', frame=f)

    sun = bpy.data.lights.new('sun', 'SUN')
    sun.energy = 2.6
    sun.color = (1.0, 0.93, 0.82)
    so = bpy.data.objects.new('sun', sun)
    sc.collection.objects.link(so)
    so.rotation_euler = (-F * 0.6 + S * 0.45 + Vector((0, 0, -0.65))).normalized().to_track_quat('-Z', 'Y').to_euler()
    world_ = bpy.data.worlds.new('w')
    sc.world = world_
    world_.use_nodes = True
    bg = world_.node_tree.nodes['Background']
    bg.inputs['Color'].default_value = (0.32, 0.55, 0.85, 1)
    bg.inputs['Strength'].default_value = 0.75

    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 14
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 3
    sc.cycles.transparent_max_bounces = 16
    sc.render.use_persistent_data = True
    sc.render.resolution_x = 432
    sc.render.resolution_y = 768
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'
    start = time.time()
    for n, f in enumerate(range(1, total + 1, 2)):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(FRAMES, 'f%04d.png' % n)
        bpy.ops.render.render(write_still=True)
        if n % 60 == 0:
            log('RENDERED', n + 1, 'seconds', round(time.time() - start, 1))
    log('RENDER DONE seconds', round(time.time() - start, 1))

try:
    main()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
with open(os.path.join(OUT, 'report.txt'), 'w') as fh:
    fh.write(chr(10).join(LOG))
