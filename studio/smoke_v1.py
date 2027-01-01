import bpy, os, math, traceback, time
import addon_utils
from mathutils import Vector, Matrix

addon_utils.enable('io_scene_fbx', default_set=True)
addon_utils.enable('io_scene_gltf2', default_set=True)

BASE = os.getcwd()
OUT = os.path.join(BASE, 'out', 'smoke')
FRAMES = os.path.join(OUT, 'frames')
os.makedirs(FRAMES, exist_ok=True)
LOG = []
TOTAL = 192
ROLES = {'hips': 'pelvis', 'pelvis': 'pelvis', 'spine.001': 'spine1', 'spine_01': 'spine1', 'spine.002': 'spine2', 'spine_02': 'spine2', 'spine.003': 'spine3', 'spine_03': 'spine3', 'neck': 'neck', 'neck_01': 'neck', 'head': 'head', 'shoulder': 'clav', 'clavicle': 'clav', 'upper_arm': 'uarm', 'upperarm': 'uarm', 'forearm': 'farm', 'lowerarm': 'farm', 'hand': 'hand', 'thigh': 'thigh', 'shin': 'shin', 'calf': 'shin', 'foot': 'foot', 'toe': 'toe', 'ball': 'toe'}
NEXT = {'clav': 'uarm', 'uarm': 'farm', 'farm': 'hand', 'thigh': 'shin', 'shin': 'foot'}

def log(*a):
    s = ' '.join(str(x) for x in a)
    LOG.append(s)
    print('PROBE', s, flush=True)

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
    return [o for o in bpy.data.objects if o not in before]

def top(o):
    while o.parent:
        o = o.parent
    return o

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
        if 'toe' + s in m and 'foot' + s in m:
            v += rest_head(arm, m['toe' + s]) - rest_head(arm, m['foot' + s])
    v.z = 0
    return v.normalized() if v.length > 1e-6 else Vector((0, -1, 0))

def material(name, col):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (col[0], col[1], col[2], 1)
    b.inputs['Roughness'].default_value = 0.8
    return m

def paint(meshes):
    cols = [('skin', (0.72, 0.45, 0.30)), ('shirt', (0.35, 0.12, 0.06)), ('trousers', (0.10, 0.07, 0.04)), ('boots', (0.03, 0.02, 0.012)), ('eye', (0.01, 0.01, 0.01))]
    mats = [material(n, c) for n, c in cols]
    for me in meshes:
        me.data.materials.clear()
        for m in mats:
            me.data.materials.append(m)
        names = [g.name.lower() for g in me.vertex_groups]
        zone = []
        for v in me.data.vertices:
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
        eye = 'eye' in me.name.lower()
        for p in me.data.polygons:
            p.material_index = 4 if eye else zone[p.vertices[0]]

def walk_weight(f):
    if f <= 64:
        return 1.0
    if f < 76:
        return (76 - f) / 12.0
    if f <= 112:
        return 0.0
    if f < 124:
        return (f - 112) / 12.0
    return 1.0

def yaw_of(f):
    x = min(1.0, max(0.0, (f - 128) / 40.0))
    return math.pi * x * x * (3 - 2 * x)

def main():
    sc = bpy.context.scene
    sc.render.fps = 24
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    tobjs = imported(lambda: bpy.ops.import_scene.fbx(filepath=os.path.join(BASE, 'vendor/characters/ubc/Superhero_Male_FullBody.fbx')))
    tgt = [o for o in tobjs if o.type == 'ARMATURE'][0]
    meshes = [o for o in tobjs if o.type == 'MESH']
    tgt.animation_data_clear()
    for pb in tgt.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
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
    log('TGT BONES', ' '.join(b.name for b in tgt.data.bones))
    log('SRC BONES', ' '.join(b.name for b in src.data.bones))
    log('ACTIONS', ' '.join(a.name for a in bpy.data.actions))
    for m in meshes:
        sk = m.data.shape_keys
        log('MESH', m.name, 'shape_keys', len(sk.key_blocks) if sk else 0, ' '.join(k.name for k in sk.key_blocks) if sk else '')
    bpy.context.view_layer.update()
    sm, tm = role_map(src), role_map(tgt)
    shared = sorted(r for r in tm if r in sm)
    log('ROLES', len(shared), ' '.join(shared))
    fs, ft = forward(src, sm), forward(tgt, tm)
    ang = math.atan2(ft.y, ft.x) - math.atan2(fs.y, fs.x)
    st = top(src)
    st.matrix_world = Matrix.Rotation(ang, 4, 'Z') @ st.matrix_world
    bpy.context.view_layer.update()
    log('FORWARD align deg', round(math.degrees(ang), 1))

    def leg(arm, m):
        return (rest_head(arm, m['pelvis']) - rest_head(arm, m['footl'])).z
    k = leg(tgt, tm) / max(1e-6, leg(src, sm))

    def find(*wants):
        acts = list(bpy.data.actions)
        for w in wants:
            for a in acts:
                if a.name.lower().startswith(w):
                    return a
        for w in wants:
            for a in acts:
                if w in a.name.lower() and 'crouch' not in a.name.lower():
                    return a
        return None
    walk = find('walk_loop', 'walk_formal_loop', 'walk')
    idle = find('idle_loop', 'idle')
    log('CLIPS', walk.name, idle.name)

    def sample(act, f):
        src.animation_data.action = act
        a, b = act.frame_range
        t = a + ((f - 1) % max(1.0, b - a))
        sc.frame_set(int(t), subframe=t - int(t))
        bpy.context.view_layer.update()
        sq = src.matrix_world.to_quaternion()
        rots = {}
        for r in shared:
            if r.startswith('hand'):
                continue
            base_r, side = r, ''
            if r[-1] in 'lr' and r[:-1] in ('clav', 'uarm', 'farm', 'thigh', 'shin', 'foot', 'toe'):
                base_r, side = r[:-1], r[-1]
            nxt = NEXT.get(base_r)
            if nxt and nxt + side in sm and nxt + side in tm:
                ds = src.matrix_world @ src.pose.bones[sm[nxt + side]].head - src.matrix_world @ src.pose.bones[sm[r]].head
                dt = rest_head(tgt, tm[nxt + side]) - rest_head(tgt, tm[r])
                rots[r] = dt.rotation_difference(ds) @ rest_rot(tgt, tm[r])
            else:
                posed = sq @ src.pose.bones[sm[r]].matrix.to_quaternion()
                rots[r] = posed @ rest_rot(src, sm[r]).inverted() @ rest_rot(tgt, tm[r])
        off = (src.matrix_world @ src.pose.bones[sm['pelvis']].head - rest_head(src, sm['pelvis'])) * k
        return rots, off

    root = bpy.data.objects.new('rig_root', None)
    sc.collection.objects.link(root)
    bpy.context.view_layer.update()
    tops = set([top(tgt)] + [top(m) for m in meshes])
    for o in tops:
        mw = o.matrix_world.copy()
        o.parent = root
        o.matrix_world = mw
    bpy.context.view_layer.update()

    order = sorted(tgt.data.bones, key=lambda b: len(b.parent_recursive))
    inv = {v: r for r, v in tm.items() if r in sm}
    tq_inv = tgt.matrix_world.to_quaternion().inverted()
    to_arm = tgt.matrix_world.to_3x3().inverted()
    prev = {}
    for f in range(1, TOTAL + 1):
        w = walk_weight(f)
        if w >= 1:
            rots, off = sample(walk, f)
        elif w <= 0:
            rots, off = sample(idle, f)
        else:
            ra, oa = sample(idle, f)
            rb, ob = sample(walk, f)
            rots = {r: ra[r].slerp(rb[r], w) for r in ra}
            off = oa.lerp(ob, w)
        if 76 <= f <= 116:
            yaw = math.radians(65) * math.sin(2 * math.pi * (f - 76) / 40)
            for r, amt in (('spine3', 0.12), ('neck', 0.45), ('head', 1.0)):
                if r in rots:
                    rots[r] = Matrix.Rotation(yaw * amt, 3, 'Z').to_quaternion() @ rots[r]
        sc.frame_set(f)
        pose = {}
        for b in order:
            rest = b.matrix_local
            if b.parent:
                local_rest = b.parent.matrix_local.inverted() @ rest
                parent_pose = pose[b.parent.name]
            else:
                local_rest = rest.copy()
                parent_pose = Matrix.Identity(4)
            chain = parent_pose @ local_rest
            r = inv.get(b.name)
            M = chain
            if r in rots:
                loc = chain.to_translation()
                if r == 'pelvis':
                    loc = rest.to_translation() + to_arm @ off
                M = Matrix.LocRotScale(loc, tq_inv @ rots[r], chain.to_scale())
            pose[b.name] = M
            basis = local_rest.inverted() @ parent_pose.inverted() @ M
            bl, bq, bs = basis.decompose()
            if b.name in prev:
                bq.make_compatible(prev[b.name])
            prev[b.name] = bq.copy()
            pb = tgt.pose.bones[b.name]
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = bq
            pb.keyframe_insert('rotation_quaternion', frame=f)
            if r == 'pelvis':
                pb.location = bl
                pb.keyframe_insert('location', frame=f)
    log('BAKED', TOTAL, 'frames')

    tip = 'toe' if 'toel' in tm and 'toer' in tm else 'foot'
    pts = []
    for f in range(1, TOTAL + 1):
        sc.frame_set(f)
        bpy.context.view_layer.update()
        mw = tgt.matrix_world
        pts.append({s: ((mw @ tgt.pose.bones[tm[tip + s]].head), (mw @ tgt.pose.bones[tm['foot' + s]].head)) for s in 'lr'})

    loc = Vector((0, 0, 0))
    locs = [loc.copy()]
    drift = []
    travelled = 0.0
    for i in range(1, TOTAL):
        f = i + 1
        if walk_weight(f) > 0.5:
            low_l = pts[i - 1]['l'][0].z + pts[i]['l'][0].z
            low_r = pts[i - 1]['r'][0].z + pts[i]['r'][0].z
            s = 'l' if low_l < low_r else 'r'
            R0 = Matrix.Rotation(yaw_of(f - 1), 3, 'Z')
            R1 = Matrix.Rotation(yaw_of(f), 3, 'Z')
            d = R0 @ pts[i - 1][s][0] - R1 @ pts[i][s][0]
            d.z = 0
            before = loc + R0 @ pts[i - 1][s][1]
            loc = loc + d
            e = loc + R1 @ pts[i][s][1] - before
            e.z = 0
            drift.append(e.length)
            travelled += d.length
        locs.append(loc.copy())
    log('WALKED metres', round(travelled, 2), 'planted ankle drift cm per frame', round(100 * sum(drift) / max(1, len(drift)), 2))
    for i in range(TOTAL):
        root.location = locs[i]
        root.rotation_euler = (0, 0, yaw_of(i + 1))
        root.keyframe_insert('location', frame=i + 1)
        root.keyframe_insert('rotation_euler', frame=i + 1)

    paint(meshes)
    sc.frame_set(1)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    low = []
    for m in meshes:
        ev = m.evaluated_get(dg)
        low.append(min((ev.matrix_world @ v.co).z for v in ev.data.vertices))
    ground_z = min(low)
    bpy.ops.mesh.primitive_plane_add(size=60, location=(0, 0, ground_z))
    g = bpy.context.object
    gm = material('ground', (0.2, 0.35, 0.14))
    nt = gm.node_tree
    tc = nt.nodes.new('ShaderNodeTexCoord')
    ch = nt.nodes.new('ShaderNodeTexChecker')
    ch.inputs['Scale'].default_value = 2.0
    ch.inputs['Color1'].default_value = (0.16, 0.29, 0.10, 1)
    ch.inputs['Color2'].default_value = (0.27, 0.43, 0.17, 1)
    nt.links.new(tc.outputs['Object'], ch.inputs['Vector'])
    nt.links.new(ch.outputs['Color'], nt.nodes['Principled BSDF'].inputs['Base Color'])
    g.data.materials.append(gm)

    side = Vector((-ft.y, ft.x, 0))
    cam = bpy.data.cameras.new('cam')
    cam.lens = 60
    co = bpy.data.objects.new('cam', cam)
    sc.collection.objects.link(co)
    sc.camera = co
    aim = bpy.data.objects.new('aim', None)
    sc.collection.objects.link(aim)
    con = co.constraints.new('TRACK_TO')
    con.target = aim
    con.track_axis = 'TRACK_NEGATIVE_Z'
    con.up_axis = 'UP_Y'
    for i in range(TOTAL):
        win = locs[max(0, i - 12):i + 13]
        c = Vector((0, 0, 0))
        for p in win:
            c += p
        c /= len(win)
        aim.location = c + Vector((0, 0, ground_z + 0.95))
        aim.keyframe_insert('location', frame=i + 1)
        co.location = c + ft * 4.6 + side * 2.0 + Vector((0, 0, ground_z + 1.7))
        co.keyframe_insert('location', frame=i + 1)

    sun = bpy.data.lights.new('sun', 'SUN')
    sun.energy = 3.0
    so = bpy.data.objects.new('sun', sun)
    sc.collection.objects.link(so)
    so.rotation_euler = (math.radians(45), math.radians(20), math.radians(30))
    world = bpy.data.worlds.new('w')
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes['Background']
    bg.inputs['Color'].default_value = (0.45, 0.62, 0.85, 1)
    bg.inputs['Strength'].default_value = 0.7

    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 12
    sc.cycles.use_denoising = False
    sc.render.resolution_x = 360
    sc.render.resolution_y = 640
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'
    start = time.time()
    for i, f in enumerate(range(1, TOTAL + 1, 2)):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(FRAMES, 'f%04d.png' % i)
        bpy.ops.render.render(write_still=True)
        if i == 0:
            log('FIRST FRAME seconds', round(time.time() - start, 1))
    log('RENDER DONE seconds', round(time.time() - start, 1))

try:
    main()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
with open(os.path.join(OUT, 'report.txt'), 'w') as fh:
    fh.write(chr(10).join(LOG))
