import bpy, os, math, traceback, random
from mathutils import Vector, Matrix

BASE = os.getcwd()
src = open(os.path.join(BASE, 'studio', 'story_engine.py')).read()
rig = open(os.path.join(BASE, 'studio', 'face_rig.py')).read()
Z = Vector((0, 0, 1))

def swap(text, old, new):
    if old not in text:
        print('PROBE ERR patch missing', old[:50])
    return text.replace(old, new, 1)

src = swap(src, 'D = MT + S * 4.0', 'D = MT + S * 17.0')
src = swap(src, 'flower_spot = at(1.9, 0.55)', 'flower_spot = at(0.8, 0.4)')
src = swap(src, "        b = beats[i]\n        if b['who'] == cid:\n            a = b['action']", "        b = beats[i]\n        if b['action'] == 'walk' and b['scene'] == 'hall':\n            return 'walk'\n        if b['who'] == cid:\n            a = b['action']")
src = swap(src, "    log('DIRECTED shots', shot_n)", "    HOOK(locals())\n    log('DIRECTED shots', shot_n)")
rig = swap(rig, 'cut(lip_d - 0.0065)\n    cut(lip_d + 0.0065)', 'cut(lip_d - 0.0052)\n    cut(lip_d + 0.0052)\n    cut(lip_d - 0.0013)\n    cut(lip_d + 0.0013)')
rig = swap(rig, '< 0.0063 and', '< 0.005 and')
rig = swap(rig, "    log('LIP polys', len(lip_polys))", "    me.materials[10] = shader('seam', (0.09, 0.01, 0.008), 0.1)\n    for i in lip_polys:\n        if abs((em.z - (mw @ me.polygons[i].center).z) - lip_d) < 0.0013:\n            me.polygons[i].material_index = 10\n    log('LIP polys', len(lip_polys))")

ns = {'__name__': 'story_lib'}
exec(compile(src[:src.rfind(chr(10) + 'try:' + chr(10) + '    main()')], 'story_lib', 'exec'), ns)
fr = {}
exec(compile(rig, 'face_rig', 'exec'), fr)
ns['lib']['make_face'] = fr['wrap_make_face'](ns['lib'], ns['old_face'])
log, upd, smooth, place = ns['log'], ns['upd'], ns['smooth'], ns['place']

def hook(L):
    beats, FR, hero, little, chars = L['beats'], L['FR'], L['hero'], L['little'], L['chars']
    F, S, co, aim, cam, sc, P = L['F'], L['S'], L['co'], L['aim'], L['cam'], L['sc'], L['P']
    hf, gf, terr, H0, D = L['hat_flower'], L['ground_flower'], L['terr'], L['H0'], L['D']
    found, falls, appear, spot = L['found'], L['falls'], L['appear'], L['flower_spot']
    rnd = random.Random(5)

    def frames(i):
        b = beats[i]
        return [f for f in FR if b['start'] <= f < b['start'] + b['frames']]

    def prog(i, f):
        return (f - beats[i]['start']) / float(beats[i]['frames'])

    def bone(ch, role):
        return ch['arm'].matrix_world @ ch['arm'].pose.bones[ch['rm'][role]].head

    def sample(i):
        out = {}
        for f in frames(i):
            sc.frame_set(f)
            upd()
            out[f] = {'hand': bone(hero, 'handr'), 'head': bone(hero, 'head'), 'hip': bone(hero, 'pelvis'), 'hat': hf.matrix_world.translation.copy(), 'hero': hero['root'].matrix_world.translation.copy(), 'little': little['root'].matrix_world.translation.copy()}
        return out

    def shot(f, pos, tgt, lens):
        co.location = pos
        co.keyframe_insert('location', frame=f)
        aim.location = tgt
        aim.keyframe_insert('location', frame=f)
        cam.lens = lens
        cam.keyframe_insert('lens', frame=f)

    def flower(f, loc, size, hat, rot=(0, 0, 0)):
        gf.location = loc
        gf.rotation_euler = rot
        gf.scale = (size, size, size)
        for path in ('location', 'rotation_euler', 'scale'):
            gf.keyframe_insert(path, frame=f)
        hf.scale = (hat, hat, hat)
        hf.keyframe_insert('scale', frame=f)

    def face_cam(f, head, dist):
        tgt = head + Z * 0.06
        shot(f, tgt + (F * 0.9 + S * 0.4).normalized() * dist, tgt, 65)

    data = sample(found)
    for f, d in data.items():
        p = prog(found, f)
        if p < 0.42:
            flower(f, spot, 2.2, 0)
        elif p < 0.62:
            x = smooth((p - 0.42) / 0.2)
            flower(f, spot.lerp(d['hand'], x), 2.2 - x, 0)
        elif p < 0.82:
            x = smooth((p - 0.62) / 0.2)
            flower(f, d['hand'].lerp(d['hat'], x) + Z * 0.12 * math.sin(math.pi * x), 1.2, 0)
        else:
            flower(f, d['hat'], 0, 1)
        if p < 0.4:
            tgt = spot + Z * 0.06
            shot(f, tgt + F * (1.15 - 0.6 * p) + S * 0.35 + Z * 0.55, tgt, 70)
        elif p < 0.8:
            tgt = d['head'] - Z * 0.3
            shot(f, tgt + F * 2.2 + S * 0.8 + Z * 0.15, tgt, 50)
        else:
            shot(f, d['hat'] + F * 0.9 + S * 0.3 + Z * 0.12, d['hat'], 65)

    data = sample(appear)
    for f, d in data.items():
        p = prog(appear, f)
        if p < 0.6:
            tgt = d['little'] + Z * 0.75
            shot(f, tgt + F * (3.3 - 1.4 * smooth(p / 0.6)) + S * 0.4 + Z * 0.25, tgt, 50)
        else:
            face_cam(f, d['head'], 1.4)

    data = sample(falls)
    start, end = None, None
    for f, d in data.items():
        p = prog(falls, f)
        if p < 0.18:
            flower(f, d['hat'], 0, 1)
            shot(f, d['hat'] + F * 1.05 + S * 0.35 + Z * 0.12, d['hat'], 60)
            continue
        if start is None:
            start = d['hat'].copy()
            end = d['hero'] + S * 0.5 + F * 0.35
            end.z = terr(end) + 0.03
        x = min(1.0, (p - 0.18) / 0.42)
        pos = start.lerp(end, x) + S * 0.16 * math.sin(x * 10) * (1 - x)
        pos.z = start.z + (end.z - start.z) * x ** 1.5
        flower(f, pos, 1.4 + 0.9 * x, 0, (7 * x * (1 - x), 5 * x * (1 - x), 4 * x))
        if p < 0.72:
            shot(f, pos + F * 1.05 + S * 0.3 + Z * (0.1 + 0.55 * x), pos, 60)
        else:
            face_cam(f, d['head'], 1.3)

    for i, b in enumerate(beats):
        if b['scene'] == 'hall' and b['action'] == 'walk':
            for f in frames(i):
                p = prog(i, f)
                if p < 0.45:
                    tgt = H0 - F * 3.0 + S * (-2.4 + 4.8 * smooth(p / 0.45)) + Z * 0.3
                    shot(f, H0 + F * 2.2 + Z * 2.0, tgt, 35)
        if b['event'] == 'door_slam':
            data = sample(i)
            for f, d in data.items():
                if prog(i, f) < 0.68:
                    tgt = D + Z * 1.05 + F * 0.4
                    shot(f, D + F * 5.0 + S * 2.3 + Z * 1.6, tgt, 45)
                else:
                    face_cam(f, d['head'], 1.4)
        if b['scene'] == 'hall' and b['action'] == 'bend':
            data = sample(i)
            first = data[frames(i)[0]]['hero']
            top = Vector((first.x, first.y, 0)) + F * 0.5
            gold = ns['lib']['shader']('coins2', (1.0, 0.65, 0.08), 0.4)
            coin = P['cyl'](gold)
            cone = P['cone'](gold)
            place(cone, top + Z * 0.08, (0.3, 0.3, 0.08))
            for n in range(60):
                a, r = rnd.random() * 6.28, rnd.random() * 0.42
                place(coin, top + S * math.cos(a) * r + F * math.sin(a) * r * 0.6 + Z * max(0.012, 0.16 - r * 0.4), (0.05, 0.05, 0.007), (rnd.uniform(-0.5, 0.5), rnd.uniform(-0.5, 0.5), 0))
            flying = [place(coin, top, (0, 0, 0)) for n in range(12)]
            for f in FR:
                p = prog(i, f)
                for n, c in enumerate(flying):
                    x = (p - 0.15 - n * 0.055) / 0.2
                    if f in data and 0 <= x <= 1:
                        c.location = (top + Z * 0.15).lerp(data[f]['hip'] + F * 0.12, x) + Z * 0.3 * math.sin(math.pi * x)
                        c.scale = (0.05, 0.05, 0.007)
                        c.rotation_euler = (x * 6, x * 4, n)
                    else:
                        c.scale = (0, 0, 0)
                    for path in ('location', 'scale', 'rotation_euler'):
                        c.keyframe_insert(path, frame=f)
            for f, d in data.items():
                if prog(i, f) < 0.55:
                    tgt = top + Z * 0.4
                    shot(f, tgt + F * 1.7 + S * 0.6 + Z * 0.9, tgt, 50)

    own = set()
    for root in [c['root'] for c in chars] + [hf, gf]:
        own.add(root.name)
        own.update(o.name for o in root.children_recursive)

    def hit_set(origin, direction, distance):
        o = origin.copy()
        left = distance
        for n in range(8):
            if left <= 0:
                return None
            hit, loc, nor, idx, obj, mx = sc.ray_cast(dg, o, direction, distance=left)
            if not hit:
                return None
            if obj.name not in own:
                return obj.name
            left -= (loc - o).length + 0.02
            o = loc + direction * 0.02
        return None

    def blocked(pos, tgt):
        d = tgt - pos
        dist = d.length
        d.normalize()
        return hit_set(pos, d, dist - 0.45) is not None

    offset, previous, fixed, stuck, inside, checked = 0.0, None, 0, 0, 0, 0
    for count, f in enumerate(FR):
        sc.frame_set(f)
        upd()
        dg = bpy.context.evaluated_depsgraph_get()
        pos, tgt = co.location.copy(), aim.location.copy()
        if previous is not None and (pos - previous).length > 0.8:
            offset = 0.0
        previous = pos.copy()
        chosen = None
        for a in (offset, 0.0, 0.35, -0.35, 0.7, -0.7, 1.05, -1.05, 1.5, -1.5):
            p2 = tgt + Matrix.Rotation(a, 3, 'Z') @ (pos - tgt)
            if not blocked(p2, tgt):
                chosen, offset = p2, a
                break
        if chosen is None:
            chosen = pos + Z * 1.4
            stuck += 1
        if (chosen - pos).length > 0.01:
            co.location = chosen
            co.keyframe_insert('location', frame=f)
            fixed += 1
        if count % 8 == 0:
            for ch in chars:
                h = ch['root'].scale.x
                if h < 0.1:
                    continue
                chest = ch['root'].matrix_world.translation + Z * 0.8 * h
                checked += 1
                for k in range(8):
                    a = k * math.pi / 4
                    name = hit_set(chest, Vector((math.cos(a), math.sin(a), 0)), 0.28)
                    if name:
                        inside += 1
                        break
    log('CAMERA frames moved to clear the view', fixed, 'still blocked', stuck, 'of', len(FR))
    log('CLEARANCE characters touching scenery', inside, 'of', checked, 'checks')

ns['HOOK'] = hook
try:
    ns['main']()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
