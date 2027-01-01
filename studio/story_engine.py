import bpy, os, math, json, traceback, time, random
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

BASE = os.getcwd()
code = open(os.path.join(BASE, 'studio', 'engine.py')).read()
lib = {'__name__': 'engine_lib'}
exec(compile(code[:code.rfind(chr(10) + 'try:')], 'engine_lib', 'exec'), lib)
log, LOG, upd, imported, shader = lib['log'], lib['LOG'], lib['upd'], lib['imported'], lib['shader']
role_map, rest_head, rest_rot, forward, NEXT = lib['role_map'], lib['rest_head'], lib['rest_rot'], lib['forward'], lib['NEXT']
OUT = os.path.join(BASE, 'out', 'story')
FRAMES = os.path.join(OUT, 'frames')
os.makedirs(FRAMES, exist_ok=True)
CHUNK = int(os.environ.get('CHUNK', '0'))
CHUNKS = int(os.environ.get('CHUNKS', '1'))
Z = Vector((0, 0, 1))
KINDS = ('happy', 'sad', 'surprised', 'angry', 'talk', 'ooh')
old_face = lib['make_face']

def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)

def rz(a):
    return Matrix.Rotation(a, 3, 'Z')

def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi

def link(o):
    bpy.context.scene.collection.objects.link(o)
    return o

def to_bone(ob, arm, bone):
    upd()
    pb = arm.pose.bones[bone]
    pm = arm.matrix_world @ pb.matrix @ Matrix.Translation((0, pb.length, 0))
    ob.parent = arm
    ob.parent_type = 'BONE'
    ob.parent_bone = bone
    ob.matrix_parent_inverse = pm.inverted()

def shape(kind, x):
    e = math.sqrt(max(0.0, 1 - x * x))
    if kind == 'happy':
        c = 0.75 * x * x - 0.2
        return c + 0.22 * e, c - 0.8 * e, 1.25
    if kind == 'sad':
        c = -0.8 * x * x + 0.3
        return c + 0.07 * e, c - 0.07 * e, 0.95
    if kind == 'surprised':
        return 0.8 * e, -0.95 * e, 0.55
    if kind == 'angry':
        c = -0.4 * x * x
        return c + 0.3 * e, c - 0.35 * e, 1.05
    if kind == 'talk':
        return 0.45 * e, -1.2 * e, 0.85
    if kind == 'ooh':
        return 0.55 * e, -0.8 * e, 0.48
    return 0.06 * e, -0.06 * e, 1.0

def make_face2(arm, body, eyes, brows, F, S, cfg, head_name):
    before = set(bpy.data.objects)
    face = old_face(arm, body, eyes, brows, F, S, cfg, head_name)
    for o in [o for o in bpy.data.objects if o not in before]:
        bpy.data.objects.remove(o, do_unlink=True)
    W = [eyes.matrix_world @ v.co for v in eyes.data.vertices]
    mid = sum(W, Vector((0, 0, 0))) / len(W)
    A = [p for p in W if (p - mid).dot(S) > 0]
    B = [p for p in W if (p - mid).dot(S) <= 0]
    ca = sum(A, Vector((0, 0, 0))) / len(A)
    cb = sum(B, Vector((0, 0, 0))) / len(B)
    em = (ca + cb) / 2
    sep = (ca - cb).length
    names = [g.name for g in body.vertex_groups]
    BW = [body.matrix_world @ v.co for v in body.data.vertices]
    cand = []
    for i, v in enumerate(body.data.vertices):
        if v.groups and names[max(v.groups, key=lambda g: g.weight).group] == head_name:
            q = BW[i] - em
            if abs(q.dot(S)) < 0.015 and q.dot(F) > -0.035:
                cand.append(BW[i].z)
    chin = max(min(cand) if cand else em.z - 0.12, em.z - 0.14)
    mz = em.z - 0.6 * (em.z - chin)
    tree = BVHTree.FromPolygons(BW, [list(p.vertices) for p in body.data.polygons])
    seen = {}
    def front(x, z):
        key = (round(x, 3), round(z, 3))
        if key in seen:
            return seen[key]
        best = None
        for dx in (-0.007, 0.0, 0.007):
            for dz in (-0.007, 0.0, 0.007):
                base = Vector((em.x, em.y, z + dz))
                hit = tree.ray_cast(base + S * (x + dx) + F * 0.5, -F)[0]
                if hit is not None:
                    d = (hit - base).dot(F)
                    best = d if best is None else max(best, d)
        seen[key] = best if best is not None else 0.085
        return seen[key]
    w0 = sep * 0.44
    u = w0 * 0.75
    N, M = 15, 5
    def grid(kind, layer):
        pts = []
        for i in range(N):
            x = -1 + 2.0 * i / (N - 1)
            e = math.sqrt(max(0.0, 1 - x * x))
            top, bot, wf = shape(kind, x)
            h = top - bot
            if layer == 'lip':
                t, b, wf, lift = top + 0.16 * e + 0.03, bot - 0.16 * e - 0.03, wf * 1.1, 0.0045
            elif layer == 'inner':
                t, b, lift = top, bot, 0.006
            elif layer == 'teeth':
                th = max(0.0, h - 0.5) * 0.36
                t, b, wf, lift = top, top - th, wf * 0.9, 0.0075
            else:
                tg = max(0.0, h - 0.7) * 0.42 * e
                t, b, wf, lift = bot + tg, bot, wf * 0.72, 0.0075
            xo = x * w0 * wf
            for j in range(M):
                zz = mz + (b + (t - b) * j / (M - 1)) * u
                pts.append(Vector((em.x, em.y, zz)) + S * xo + F * (front(xo, zz) + lift))
        return pts
    faces = []
    for i in range(N - 1):
        for j in range(M - 1):
            a = i * M + j
            faces.append((a, a + M, a + M + 1, a + 1))
    mouth = {k: [] for k in KINDS}
    for layer, col in (('lip', (0.2, 0.04, 0.03)), ('inner', (0.02, 0.001, 0.003)), ('teeth', (0.85, 0.83, 0.76)), ('tongue', (0.5, 0.07, 0.08))):
        me = bpy.data.meshes.new(layer)
        me.from_pydata(grid('neutral', layer), [], faces)
        me.materials.append(shader('m_' + layer, col, 1.0, False))
        ob = link(bpy.data.objects.new('mouth_' + layer, me))
        ob.shape_key_add(name='Basis', from_mix=False)
        for kind in KINDS:
            k = ob.shape_key_add(name=kind, from_mix=False)
            for i, p in enumerate(grid(kind, layer)):
                k.data[i].co = p
            mouth[kind].append(k)
        to_bone(ob, arm, head_name)
    upd()
    face['mouth'] = mouth
    face['box'] = (em.copy(), mz, w0, u)
    log('MOUTH built', cfg['id'], 'below eyes cm', round((em.z - mz) * 100, 1))
    return face

lib['make_face'] = make_face2

def mesh_of(op, mat):
    op()
    o = bpy.context.object
    me = o.data
    me.materials.clear()
    me.materials.append(mat)
    bpy.data.objects.remove(o, do_unlink=True)
    return me

def place(me, loc, scale=(1, 1, 1), rot=(0, 0, 0), parent=None):
    o = link(bpy.data.objects.new('p', me))
    o.location = loc
    o.scale = scale
    o.rotation_euler = rot
    if parent:
        o.parent = parent
    return o

def empty(loc=(0, 0, 0)):
    o = link(bpy.data.objects.new('e', None))
    o.location = loc
    return o

def prims():
    P = {}
    P['cube'] = lambda m: mesh_of(lambda: bpy.ops.mesh.primitive_cube_add(size=2), m)
    P['cone'] = lambda m: mesh_of(lambda: bpy.ops.mesh.primitive_cone_add(vertices=10, radius1=1, depth=2), m)
    P['cyl'] = lambda m: mesh_of(lambda: bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=1, depth=2), m)
    P['ico'] = lambda m: mesh_of(lambda: bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=1), m)
    return P

def make_flower(P):
    root = empty()
    petal = P['ico'](shader('petal', (0.03, 0.1, 0.95), 0.9))
    heart = P['ico'](shader('heart', (1.0, 0.7, 0.05), 0.9))
    stem = P['cyl'](shader('stem', (0.05, 0.3, 0.04), 0.3))
    for i in range(5):
        a = i * 2 * math.pi / 5
        place(petal, (math.cos(a) * 0.028, math.sin(a) * 0.028, 0.06), (0.026, 0.026, 0.009), parent=root)
    place(heart, (0, 0, 0.068), (0.014, 0.014, 0.012), parent=root)
    place(stem, (0, 0, 0.03), (0.005, 0.005, 0.03), parent=root)
    return root

def make_hat(P, ch, F, S):
    arm = ch['arm']
    body = [o for o in arm.children_recursive if o.type == 'MESH' and len(o.data.materials) >= 8][0]
    names = [g.name.lower() for g in body.vertex_groups]
    hp = arm.matrix_world @ arm.pose.bones[ch['rm']['head']].head
    hs = ch['cfg'].get('head', 1.0)
    pts = [hp + (body.matrix_world @ v.co - hp) * hs for v in body.data.vertices if v.groups and names[max(v.groups, key=lambda g: g.weight).group] == 'head']
    top = max(p.z for p in pts)
    upper = [p for p in pts if p.z > top - 0.1]
    c = sum(upper, Vector((0, 0, 0))) / len(upper)
    w = max(abs((p - c).dot(S)) for p in upper)
    base = Vector((c.x, c.y, top - 0.045))
    felt = shader('felt', (0.1, 0.05, 0.02), 0.25)
    band = shader('band', (0.4, 0.03, 0.02), 0.4)
    parts = [place(P['cyl'](felt), base, (w * 1.6, w * 1.6, 0.007)), place(P['cyl'](felt), base + Z * 0.05, (w * 1.02, w * 1.02, 0.05)), place(P['cyl'](band), base + Z * 0.018, (w * 1.05, w * 1.05, 0.012))]
    fl = make_flower(P)
    fl.location = base + S * w * 0.55 + F * w * 1.05 + Z * 0.01
    fl.rotation_euler = (math.radians(45), 0, math.atan2(S.y, S.x))
    upd()
    for o in parts + [fl]:
        to_bone(o, arm, ch['rm']['head'])
    upd()
    return fl

def fix_face(ch, F, S):
    arm = ch['arm']
    bodies = [o for o in arm.children_recursive if o.type == 'MESH' and len(o.data.materials) == 8]
    if bodies:
        b = bodies[0]
        names = [g.name.lower() for g in b.vertex_groups]
        rot = b.matrix_world.to_3x3().normalized()
        skin = b.data.materials[0]
        clear = bpy.data.materials.new('clear')
        clear.use_nodes = True
        nt = clear.node_tree
        nt.nodes.clear()
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        nt.links.new(tr.outputs[0], out.inputs['Surface'])
        for m in (skin, skin, skin, skin, clear):
            b.data.materials.append(m)
        for p in b.data.polygons:
            if p.material_index == 0:
                v = b.data.vertices[p.vertices[0]]
                if v.groups and names[max(v.groups, key=lambda g: g.weight).group] == 'head' and (rot @ p.normal).dot(F) > 0.05:
                    p.material_index = 8
    if ch['cfg'].get('beard'):
        em, mz, w0, u = ch['face']['box']
        rootm = ch['root'].matrix_world
        for o in [o for o in arm.children_recursive if o.type == 'MESH' and o.data.materials and o.data.materials[0] and o.data.materials[0].name.startswith('hair')]:
            mw = o.matrix_world
            W = [mw @ v.co for v in o.data.vertices]
            h = ch['cfg'].get('height', 1.0)
            ez = (rootm @ Vector((em.x, em.y, em.z))).z
            mzw = (rootm @ Vector((em.x, em.y, mz))).z
            if max(p.z for p in W) > ez + 0.03 * h:
                continue
            inv = mw.inverted()
            cx = (rootm @ em).dot(S)
            for v, p in zip(o.data.vertices, W):
                if abs(p.dot(S) - cx) < w0 * 1.4 * h and mzw - u * 1.5 * h < p.z < mzw + u * 1.0 * h:
                    v.co = inv @ (p - F * 0.06 * h)

def main():
    sc = bpy.context.scene
    sc.render.fps = 24
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    spec = json.load(open(os.path.join(BASE, 'shots', 'story_spec.json')))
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
    FR = list(range(1, total + 1, 2))
    om = lib['outline_material']()
    chars = [lib['make_character'](c, om) for c in spec['characters']]
    hero, little = chars[0], chars[1]
    byid = {c['id']: c for c in chars}
    F, S = hero['F'], hero['S']
    P = prims()
    for ch in chars:
        fix_face(ch, F, S)
    hat_flower = make_hat(P, hero, F, S)
    log('CHARACTERS ready, frames', total, 'drawn', len(FR))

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
    shared = sorted(r for r in hero['rm'] if r in sm)
    src_q = {r: rest_rot(src, sm[r]) for r in shared}
    src_pelvis = rest_head(src, sm['pelvis'])
    src_leg = (rest_head(src, sm['pelvis']) - rest_head(src, sm['footl'])).z
    def find(prefix):
        for a in bpy.data.actions:
            if a.name.lower().startswith(prefix):
                return a
        return None
    clips = {}
    idle_act = find('idle_loop')
    for key, prefix in (('walk', 'walk_loop'), ('run', 'jog_fwd'), ('idle', 'idle_loop'), ('talk', 'idle_talking'), ('crouch', 'crouch_idle'), ('hit', 'hit_chest')):
        act = find(prefix) or idle_act
        log('CLIP', key, act.name)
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

    for b in beats:
        if b.get('who') not in byid:
            b['who'] = hero['id']
        s = b.get('shots') or ['medium']
        b['shots'] = [s] if isinstance(s, str) else list(s)[:2]
        b['scene'] = b.get('scene') if b.get('scene') in ('mountain', 'hall', 'exit') else 'mountain'
        b['event'] = b.get('event') or 'none'
        b['speaker'] = b.get('speaker') or 'narrator'
        b['action'] = b.get('action') or 'idle'
        b['emotion'] = b.get('emotion') or 'neutral'
    appear = next((i for i, b in enumerate(beats) if b['event'] == 'man_appears'), next((i for i, b in enumerate(beats) if b['who'] == little['id']), 0))
    found = next((i for i, b in enumerate(beats) if b['event'] == 'flower_found'), 1)
    falls = next((i for i, b in enumerate(beats) if b['event'] == 'flower_falls'), len(beats) - 1)
    slam = next((i for i, b in enumerate(beats) if b['event'] == 'door_slam'), None)

    def little_on(i):
        return i >= appear and beats[i]['scene'] != 'exit'

    def action_of(cid, i):
        b = beats[i]
        if b['who'] == cid:
            a = b['action']
            return 'talk' if a == 'idle' and b['speaker'] == cid else a
        return 'talk' if b['speaker'] == cid else 'idle'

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
                rots[r] = (ch['head'][nxt + side] - ch['head'][r]).rotation_difference(data[nxt + side][1] - data[r][1]) @ ch['rest'][r]
            else:
                rots[r] = data[r][0] @ src_q[r].inverted() @ ch['rest'][r]
        off = (data['pelvis'][1] - src_pelvis) * ((ch['head']['pelvis'] - ch['head']['footl']).z / src_leg)
        return rots, off

    def turn(rots, r, ang, axis):
        if r in rots:
            rots[r] = Matrix.Rotation(ang, 3, axis).to_quaternion() @ rots[r]

    def pose_for(ch, i, f):
        cid = ch['id']
        b = beats[i]
        act = action_of(cid, i)
        p = max(0.0, min(1.0, (f - b['start']) / float(b['frames'])))
        key = {'walk': 'walk', 'climb': 'walk', 'run': 'run', 'talk': 'talk'}.get(act, 'idle')
        data = clips[key]
        rots, off = rots_for(ch, data[(f - 1) % len(data)])
        if act == 'surprise' and p < 0.5:
            h = clips['hit']
            rots, off = rots_for(ch, h[min(len(h) - 1, int(p * 2 * len(h)))])
        if act == 'bend':
            w = math.sin(math.pi * p)
            c = clips['crouch']
            cr, co_ = rots_for(ch, c[(f - 1) % len(c)])
            rots = {r: rots[r].slerp(cr[r], w) for r in rots}
            off = off.lerp(co_, w)
            for r, amt in (('spine2', 0.3), ('spine3', 0.5), ('neck', 0.6), ('head', 0.6)):
                turn(rots, r, amt * w, S)
        if act in ('look_around', 'look_back'):
            yaw = math.radians(65) * math.sin(2 * math.pi * p) if act == 'look_around' else math.radians(95) * math.sin(math.pi * p)
            for r, amt in (('spine3', 0.25), ('neck', 0.6), ('head', 1.0)):
                turn(rots, r, yaw * amt, Z)
        if act == 'sad':
            for r, amt in (('spine3', 0.15), ('neck', 0.35), ('head', 0.55)):
                turn(rots, r, amt * smooth(p * 2), S)
        if act == 'beckon':
            H = ch['head']
            right = H['uarmr'] - H['uarml']
            right.z = 0
            right.normalize()
            d1 = (right * 0.6 + F * 0.65 - Z * 0.15).normalized()
            d2 = (F * 0.35 + Z * 0.9 + right * 0.5 * math.sin(f * 0.5)).normalized()
            rots['uarmr'] = (H['farmr'] - H['uarmr']).rotation_difference(d1) @ ch['rest']['uarmr']
            rots['farmr'] = (H['handr'] - H['farmr']).rotation_difference(d2) @ ch['rest']['farmr']
        hunch = math.radians(ch['cfg'].get('hunch', 0))
        nod = 0.08 * math.sin(f * 0.33) * timing['mouth'][f - 1] if b['speaker'] == cid else 0.0
        for r, amt in (('spine2', 0.5), ('spine3', 1.0), ('neck', 0.6), ('head', 0.12)):
            turn(rots, r, hunch * amt + (nod if r == 'head' else 0.0), S)
        return rots, off

    for ch in chars:
        arm = ch['arm']
        order = sorted(arm.data.bones, key=lambda b: len(b.parent_recursive))
        inv = {v: r for r, v in ch['rm'].items() if r in sm and not r.startswith('hand')}
        prev = {}
        for f in FR:
            i = beat_of(f)
            rots, off = pose_for(ch, i, f)
            since = f - beats[i]['start']
            if i > 0 and since < 8 and beats[i]['scene'] == beats[i - 1]['scene']:
                ro, oo = pose_for(ch, i - 1, f)
                w = since / 8.0
                rots = {r: ro.get(r, rots[r]).slerp(rots[r], w) for r in rots}
                off = oo.lerp(off, w)
            sc.frame_set(f)
            pose = {}
            for bone in order:
                rest = bone.matrix_local
                if bone.parent:
                    local_rest = bone.parent.matrix_local.inverted() @ rest
                    pp = pose[bone.parent.name]
                else:
                    local_rest = rest.copy()
                    pp = Matrix.Identity(4)
                chain = pp @ local_rest
                r = inv.get(bone.name)
                if r not in rots:
                    pose[bone.name] = chain
                    continue
                loc = chain.to_translation()
                if r == 'pelvis':
                    loc = rest.to_translation() + ch['to_arm'] @ off
                M = Matrix.LocRotScale(loc, ch['tq_inv'] @ rots[r], chain.to_scale())
                pose[bone.name] = M
                bl, bq, bs = (local_rest.inverted() @ pp.inverted() @ M).decompose()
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

    pts = {c['id']: {} for c in chars}
    for f in FR:
        sc.frame_set(f)
        upd()
        for ch in chars:
            arm, rm = ch['arm'], ch['rm']
            mw = arm.matrix_world
            pts[ch['id']][f] = {k: (mw @ arm.pose.bones[rm[k]].head) for k in ('toel', 'toer', 'head')}

    origins = lib['make_sets'](F, S)
    H0 = origins['hall']
    MT = S * -200
    rnd = random.Random(11)

    def terr(p):
        s = (p - MT).dot(S)
        return max(0.0, min(s + 2.0, 26.0)) * 0.22

    def ground(scene, p):
        return 0.0 if scene == 'hall' else terr(p)

    D = MT + S * 4.0
    D.z = terr(D)
    FS = math.atan2(S.y, S.x)
    V, Fc = [], []
    ns, nt_ = 81, 40
    for a in range(ns):
        s = -40 + a
        for c in range(nt_):
            t = -62 + c * 2.0
            q = MT + S * s + F * t
            bump = rnd.uniform(-0.25, 0.25) if abs(t) > 4 else 0.0
            V.append((q.x, q.y, terr(q) + bump - 0.01))
    for a in range(ns - 1):
        for c in range(nt_ - 1):
            k = a * nt_ + c
            Fc.append((k, k + nt_, k + nt_ + 1, k + 1))
    me = bpy.data.meshes.new('terrain')
    me.from_pydata(V, [], Fc)
    me.materials.append(shader('hill', (0.1, 0.26, 0.045), 0.12))
    link(bpy.data.objects.new('terrain', me))
    PV = []
    for a in range(ns):
        s = -40 + a
        for t in (-0.55, 0.55):
            q = MT + S * s + F * t
            PV.append((q.x, q.y, terr(q) + 0.005))
    pm = bpy.data.meshes.new('path')
    pm.from_pydata(PV, [], [(2 * a, 2 * a + 2, 2 * a + 3, 2 * a + 1) for a in range(ns - 1)])
    pm.materials.append(shader('dirt', (0.3, 0.17, 0.07), 0.12))
    link(bpy.data.objects.new('path', pm))
    def at(s, t, dz=0.0):
        q = MT + S * s + F * t
        q.z = terr(q) + dz
        return q
    trunk = P['cyl'](shader('trunk2', (0.12, 0.06, 0.025), 0.1))
    leafa = P['cone'](shader('leafa', (0.02, 0.13, 0.05), 0.15))
    leafb = P['cone'](shader('leafb', (0.07, 0.2, 0.04), 0.15))
    rock = P['ico'](shader('rock2', (0.17, 0.16, 0.15), 0.1))
    grass = P['cone'](shader('grass2', (0.2, 0.42, 0.07), 0.2))
    mtn = P['cone'](shader('mtn2', (0.08, 0.12, 0.22), 0.38))
    snow = P['cone'](shader('snow2', (0.85, 0.87, 0.95), 0.4))
    cloud = P['ico'](shader('cloud', (0.9, 0.93, 1.0), 0.65))
    for i in range(110):
        p = at(rnd.uniform(-28, 30), -rnd.uniform(4.5, 34))
        h = rnd.uniform(0.8, 1.7)
        place(trunk, p + Z * 0.4 * h, (0.1 * h, 0.1 * h, 0.5 * h))
        place(rnd.choice((leafa, leafb)), p + Z * 1.6 * h, (0.7 * h, 0.7 * h, 1.05 * h))
    for i in range(500):
        s, t = rnd.uniform(-9, 11), rnd.choice((-1, 1)) * rnd.uniform(0.7, 7)
        place(grass, at(s, t, 0.04), (0.018, 0.018, rnd.uniform(0.04, 0.12)))
    for i in range(40):
        s, t = rnd.uniform(-20, 24), -rnd.uniform(1.8, 14)
        r = rnd.uniform(0.12, 0.55)
        place(rock, at(s, t, r * 0.25), (r, r * 0.8, r * 0.6), (0, 0, rnd.random() * 6))
    for i in range(11):
        h = rnd.uniform(9, 19)
        p = MT + S * ((i - 5) * 11) - F * rnd.uniform(46, 60)
        place(mtn, p + Z * h, (h * 1.05, h * 1.05, h))
        place(snow, p + Z * 1.7 * h, (h * 0.33, h * 0.33, h * 0.31))
    for i in range(16):
        p = MT + S * rnd.uniform(-45, 45) - F * rnd.uniform(35, 55) + Z * rnd.uniform(18, 30)
        for j in range(4):
            place(cloud, p + S * (j * 1.6) + Z * rnd.uniform(-0.3, 0.3), (2.0, 1.2, 0.8))

    wool = P['ico'](shader('wool', (0.82, 0.8, 0.74), 0.25))
    dark = P['ico'](shader('sheepface', (0.04, 0.03, 0.025), 0.15))
    leg = P['cyl'](shader('sheepleg', (0.04, 0.03, 0.025), 0.15))
    sheep = []
    for s0, t0 in ((-6.2, -1.4), (-5.2, -2.4), (-3.4, -1.9), (-1.0, -2.8), (1.4, -2.2), (-7.4, -2.6)):
        e = empty(at(s0, t0))
        e.rotation_euler = (0, 0, FS)
        place(wool, (0, 0, 0.4), (0.34, 0.23, 0.22), parent=e)
        for j in range(7):
            place(wool, (rnd.uniform(-0.24, 0.2), rnd.uniform(-0.12, 0.12), rnd.uniform(0.44, 0.55)), (0.13, 0.12, 0.11), parent=e)
        place(dark, (0.38, 0, 0.52), (0.12, 0.09, 0.1), parent=e)
        for lx in (-0.18, 0.18):
            for ly in (-0.11, 0.11):
                place(leg, (lx, ly, 0.13), (0.033, 0.033, 0.13), parent=e)
        sheep.append((e, s0, t0))

    cliff = P['cube'](shader('cliff', (0.13, 0.12, 0.12), 0.1))
    hole = P['cube'](shader('hole', (0.005, 0.003, 0.002), 1.0, False))
    wood = shader('wood', (0.16, 0.07, 0.025), 0.18)
    iron = P['cube'](shader('iron', (0.03, 0.03, 0.035), 0.3))
    for sx, sz, w, h in ((-1.5, 1.4, 0.9, 1.6), (1.5, 1.4, 0.9, 1.6), (0.0, 2.65, 0.65, 0.65)):
        place(cliff, D + S * sx + Z * sz - F * 0.25, (w, 0.45, h), (0, 0, FS))
    for i in range(40):
        sx = rnd.uniform(-3.4, 3.4)
        sz = rnd.uniform(2.2, 3.8) if abs(sx) < 1.4 else rnd.uniform(0.0, 3.0)
        r = rnd.uniform(0.4, 0.85)
        place(rock, D + S * sx + Z * sz - F * rnd.uniform(0.3, 0.9), (r, r, r * 0.8), (rnd.random(), rnd.random(), rnd.random() * 6))
    place(hole, D - F * 0.5 + Z * 1.0, (0.62, 0.02, 1.05), (0, 0, FS))
    hinge = empty(D - S * 0.55 + F * 0.22)
    bm = bpy.data.meshes.new('door')
    xs, ys, zs = (0.0, 1.1), (-0.045, 0.045), (0.0, 2.0)
    dv = [(x, y, z) for x in xs for y in ys for z in zs]
    bm.from_pydata(dv, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (1, 5, 7, 3), (0, 2, 6, 4)])
    bm.materials.append(wood)
    place(bm, (0, 0, 0), parent=hinge)
    for z in (0.35, 1.0, 1.65):
        place(iron, (0.55, 0, z), (0.54, 0.06, 0.04), parent=hinge)

    ground_flower = make_flower(P)
    flower_spot = at(1.9, 0.55)
    fall_spot = D + F * 0.9 + S * 0.5
    fall_spot.z = terr(fall_spot)
    spark = P['ico'](shader('spark', (1.0, 0.8, 0.25), 5.0, False))
    sparks = [(place(spark, (0, 0, 0), (0, 0, 0)), Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.4, 1.2))).normalized()) for i in range(34)]

    for lx, ly in ((-1.5, 2.2), (1.5, 2.2)):
        lt = bpy.data.lights.new('hallfill', 'POINT')
        lt.energy = 60
        lt.color = (1.0, 0.8, 0.5)
        o = link(bpy.data.objects.new('hallfill', lt))
        o.location = H0 + S * lx + F * ly + Z * 2.2

    cam = bpy.data.cameras.new('cam')
    cam.clip_start = 0.05
    cam.clip_end = 500
    co = link(bpy.data.objects.new('cam', cam))
    sc.camera = co
    aim = empty()
    con = co.constraints.new('TRACK_TO')
    con.target = aim
    con.track_axis = 'TRACK_NEGATIVE_Z'
    con.up_axis = 'UP_Y'

    def yaw_to(d):
        return wrap(math.atan2(d.y, d.x) - math.atan2(F.y, F.x))

    for ch in chars:
        ch['loc'] = MT.copy()
        ch['yaw'] = 0.0
    sheep_s = 0.0
    shot_id = None
    shot_n = 0
    prev_f = None
    fixed = {}
    for f in FR:
        i = beat_of(f)
        b = beats[i]
        scene = b['scene']
        p = (f - b['start']) / float(b['frames'])
        actor = byid[b['who']]
        other = little if actor is hero else hero
        cut = prev_f is None or beat_of(prev_f) != i
        anchor = {'mountain': MT + S * 1.0, 'hall': H0, 'exit': D}[scene]
        if cut:
            side = -1 if actor is hero else 1
            a = b['action']
            actor['loc'] = anchor + S * side * 0.75
            other['loc'] = anchor - S * side * 0.75
            if scene == 'mountain' and a in ('climb', 'walk'):
                actor['loc'] = MT - S * 4.6
                other['loc'] = MT - S * 2.6 - F * 0.7
            if scene == 'hall' and a == 'walk':
                actor['loc'] = H0 - F * 2.6 + S * side * 0.5
                other['loc'] = H0 - F * 1.4 - S * side * 0.5
            if scene == 'hall' and a == 'run':
                actor['loc'] = H0 - F * 2.0
            if scene == 'exit':
                actor['loc'] = D + F * (0.5 if a == 'run' else 1.7)
                other['loc'] = D - F * 4.0
        for ch in chars:
            act = action_of(ch['id'], i)
            oth = little if ch is hero else hero
            seen_other = little_on(i) if ch is hero else True
            prev_yaw = ch['yaw']
            if act in ('climb', 'walk'):
                d = S if scene == 'mountain' else F
            elif act == 'run':
                d = F
            elif act in ('sad', 'look_back', 'look_around'):
                d = F + S * 0.25
            elif act == 'bend':
                d = F * 0.5 + S
            elif seen_other:
                delta = oth['loc'] - ch['loc']
                delta.z = 0
                d = delta.normalized() + F * 0.9
            else:
                d = F
            target = yaw_to(d)
            if cut:
                ch['yaw'] = target
                prev_yaw = target
            else:
                ch['yaw'] += max(-0.14, min(0.14, wrap(target - ch['yaw'])))
            if not cut and act in ('climb', 'walk'):
                Pt = pts[ch['id']]
                k = 'toel' if Pt[prev_f]['toel'].z + Pt[f]['toel'].z < Pt[prev_f]['toer'].z + Pt[f]['toer'].z else 'toer'
                mv = rz(prev_yaw) @ Pt[prev_f][k] - rz(ch['yaw']) @ Pt[f][k]
                mv.z = 0
                ch['loc'] = ch['loc'] + mv
            elif not cut and act == 'run':
                ch['loc'] = ch['loc'] + rz(ch['yaw']) @ F * (2.6 * ch['cfg'].get('height', 1.0) / 12.0)
            h = ch['cfg'].get('height', 1.0)
            gz = ground(scene, ch['loc'])
            ch['gz'] = gz
            ch['root'].location = (ch['loc'].x, ch['loc'].y, gz - ch['z0'] * h)
            ch['root'].rotation_euler = (0, 0, ch['yaw'])
            s = h
            if ch is little:
                if not little_on(i):
                    s = 0.0005
                elif i == appear:
                    x = min(1.0, p * 5.0)
                    s = max(0.0005, h * (smooth(x) + 0.25 * math.sin(math.pi * x)))
            ch['root'].scale = (s, s, s)
            ch['root'].keyframe_insert('location', frame=f)
            ch['root'].keyframe_insert('rotation_euler', frame=f)
            ch['root'].keyframe_insert('scale', frame=f)
        if b['action'] in ('climb', 'walk') and scene == 'mountain':
            sheep_s += 0.04
        for n, (e, s0, t0) in enumerate(sheep):
            q = at(s0 + sheep_s, t0)
            e.location = q + Z * abs(math.sin(f * 0.17 + n)) * 0.025
            e.keyframe_insert('location', frame=f)
        for obj, direc in sparks:
            if i == appear and p < 0.45:
                x = p / 0.45
                obj.location = little['loc'] + Z * (little['gz'] + 0.6) + direc * (0.15 + 1.2 * x)
                r = 0.035 * (1 - x) + 0.004
                obj.scale = (r, r, r)
            else:
                obj.scale = (0, 0, 0)
            obj.keyframe_insert('location', frame=f)
            obj.keyframe_insert('scale', frame=f)
        have = (i > found or (i == found and p > 0.6)) and i < falls
        hat_flower.scale = (1, 1, 1) if have else (0, 0, 0)
        hat_flower.keyframe_insert('scale', frame=f)
        lost = i >= falls
        on_ground = lost or i < found or (i == found and p <= 0.6)
        ground_flower.location = fall_spot if lost else flower_spot
        ground_flower.scale = (2.2, 2.2, 2.2) if on_ground else (0, 0, 0)
        ground_flower.keyframe_insert('location', frame=f)
        ground_flower.keyframe_insert('scale', frame=f)
        opened = 1.75
        if slam is not None and i > slam:
            opened = 0.0
        elif slam is not None and i == slam:
            opened = 1.75 * (1 - smooth((p - 0.3) / 0.1))
        hinge.rotation_euler = (0, 0, FS + opened)
        hinge.keyframe_insert('rotation_euler', frame=f)

        shots = b['shots']
        k = min(len(shots) - 1, int(p * len(shots)))
        sp = max(0.0, min(1.0, p * len(shots) - k))
        shot = shots[k]
        h = actor['cfg'].get('height', 1.0)
        hh = h * actor['cfg'].get('head', 1.0)
        base = actor['loc'].copy()
        base.z = actor['gz']
        head = actor['loc'] + rz(actor['yaw']) @ pts[actor['id']][f]['head']
        head.z = pts[actor['id']][f]['head'].z + actor['gz'] - (0.0)
        if (i, k) != shot_id:
            shot_id = (i, k)
            shot_n += 1
            fwd = rz(actor['yaw']) @ F
            front = (fwd * 0.7 + F * 0.8).normalized()
            front = rz(0.3 if shot_n % 2 else -0.3) @ front
            fixed = {'front': front, 'fwd': fwd, 'base': base.copy()}
        front, fwd = fixed['front'], fixed['fwd']
        lens = 50
        if shot == 'establishing':
            tgt = base + Z * 1.4
            pos = tgt + rz(0.6 - 0.5 * sp) @ F * (15.0 - 4.0 * sp) + Z * (3.6 - 1.4 * sp)
            lens = 30
        elif shot == 'wide':
            tgt = base + Z * 0.9
            pos = tgt + front * 5.8 + Z * 0.8
            lens = 40
        elif shot == 'close':
            tgt = head + Z * 0.06 * hh
            pos = tgt + front * (1.35 * hh) * (1.1 - 0.15 * sp)
            lens = 65
        elif shot == 'low':
            tgt = head - Z * 0.25 * h
            pos = tgt + front * 2.7 * h - Z * 0.95 * h
            lens = 38
        elif shot == 'high':
            tgt = base + Z * 0.7
            pos = tgt + front * 3.8 + Z * (3.0 + sp * 0.6)
            lens = 42
        elif shot == 'side_track':
            sd = Z.cross(fwd)
            if sd.dot(F) < 0:
                sd = -sd
            tgt = base + Z * 0.95
            pos = tgt + sd * 5.6 + Z * 0.5
            lens = 45
        elif shot == 'orbit':
            tgt = head - Z * 0.25 * h
            pos = tgt + rz(-0.9 + 1.8 * sp) @ front * 3.4 * h + Z * 0.4
        elif shot == 'over_shoulder' and (little_on(i) or actor is little):
            d = other['loc'] - actor['loc']
            d.z = 0
            d.normalize()
            perp = Z.cross(d)
            if perp.dot(F) < 0:
                perp = -perp
            oh = other['cfg'].get('height', 1.0)
            pos = other['loc'] + d * 1.0 + perp * 0.75
            pos.z = other['gz'] + 1.9 * oh + 0.1
            tgt = head - Z * 0.08
            lens = 55
        elif shot == 'crane_up':
            tgt = base + Z * 0.9
            pos = tgt + front * 5.4 + Z * (-0.5 + 3.4 * smooth(sp))
            lens = 40
        elif shot == 'push_in':
            tgt = head - Z * 0.2 * h
            pos = tgt + front * (5.4 - 3.4 * smooth(sp)) * max(0.75, h) + Z * 0.25
        elif shot == 'pull_out':
            tgt = head - Z * 0.3 * h
            pos = tgt + front * (1.9 + 5.0 * smooth(sp)) + Z * (0.2 + 1.2 * sp)
            lens = 42
        elif shot == 'pan':
            sd = Z.cross(front)
            pos = fixed['base'] + front * 5.8 + Z * 1.6
            tgt = fixed['base'] + Z * 0.9 + sd * (-2.4 + 4.8 * smooth(sp))
            lens = 40
        else:
            tgt = head - Z * 0.25 * h
            pos = tgt + front * 2.7 * h * (1.08 - 0.12 * sp) + Z * 0.15
        if scene != 'hall':
            pos.z = max(pos.z, terr(pos) + 0.18)
        else:
            pos.z = max(pos.z, 0.18)
        if slam is not None and i == slam and 0.4 <= p < 0.56:
            pos += Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))) * 0.05
        co.location = pos
        co.keyframe_insert('location', frame=f)
        aim.location = tgt
        aim.keyframe_insert('location', frame=f)
        cam.lens = lens
        cam.keyframe_insert('lens', frame=f)
        prev_f = f
    log('DIRECTED shots', shot_n)

    for n, ch in enumerate(chars):
        cid = ch['id']
        face = ch['face']
        weights = {k: 0.0 for k in ('happy', 'sad', 'surprised', 'angry')}
        for f in FR:
            i = beat_of(f)
            b = beats[i]
            if b['who'] == cid or b['speaker'] == cid:
                emo = b['emotion']
            else:
                emo = b['emotion'] if b['emotion'] in ('surprised', 'happy') else 'neutral'
            for k in weights:
                goal = 1.0 if k == emo else 0.0
                weights[k] += max(-0.34, min(0.34, goal - weights[k]))
            amp = min(1.0, timing['mouth'][f - 1] * 1.35) if b['speaker'] == cid else 0.0
            o = max(0.0, math.sin(f * 0.45)) * 0.7
            for kind, keys in face['mouth'].items():
                if kind == 'talk':
                    val = amp * (1 - o)
                elif kind == 'ooh':
                    val = amp * o
                else:
                    val = weights[kind] * (1.0 - amp)
                for key in keys:
                    key.value = val
                    key.keyframe_insert('value', frame=f)
            for kind, key in face['brows'].items():
                key.value = weights[kind]
                key.keyframe_insert('value', frame=f)
            face['blink'].value = 1.0 if (f + n * 29) % 70 < 4 else 0.0
            face['blink'].keyframe_insert('value', frame=f)
            face['wide'].value = weights['surprised']
            face['wide'].keyframe_insert('value', frame=f)

    for name, energy, direc, col in (('sun', 2.5, -F * 0.5 + S * 0.55 - Z * 0.65, (1.0, 0.92, 0.8)), ('fill', 0.7, -F * 0.9 - S * 0.4 - Z * 0.25, (0.7, 0.8, 1.0))):
        sun = bpy.data.lights.new(name, 'SUN')
        sun.energy = energy
        sun.color = col
        so = link(bpy.data.objects.new(name, sun))
        so.rotation_euler = direc.normalized().to_track_quat('-Z', 'Y').to_euler()
    world = bpy.data.worlds.new('sky')
    sc.world = world
    world.use_nodes = True
    wt = world.node_tree
    bg = wt.nodes['Background']
    tc = wt.nodes.new('ShaderNodeTexCoord')
    sx = wt.nodes.new('ShaderNodeSeparateXYZ')
    ramp = wt.nodes.new('ShaderNodeValToRGB')
    wt.links.new(tc.outputs['Generated'], sx.inputs[0])
    wt.links.new(sx.outputs['Z'], ramp.inputs[0])
    ramp.color_ramp.elements[0].color = (0.72, 0.83, 0.95, 1)
    ramp.color_ramp.elements[1].position = 0.45
    ramp.color_ramp.elements[1].color = (0.13, 0.32, 0.75, 1)
    wt.links.new(ramp.outputs[0], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 0.85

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
    mine = list(range(len(FR)))[CHUNK::CHUNKS]
    for count, n in enumerate(mine):
        sc.frame_set(FR[n])
        sc.render.filepath = os.path.join(FRAMES, 'f%05d.png' % n)
        bpy.ops.render.render(write_still=True)
        if count == 0:
            log('FIRST FRAME seconds', round(time.time() - start, 1))
    log('RENDER DONE frames', len(mine), 'seconds', round(time.time() - start, 1))

try:
    main()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
