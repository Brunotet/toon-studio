import bpy, os, math, traceback, random
from mathutils import Vector, Matrix

BASE = os.getcwd()
Z = Vector((0, 0, 1))
code = open(os.path.join(BASE, 'studio', 'story_v2.py')).read()
mark = "ns = {'__name__': 'story_lib'}"
head, tail = code.split(mark)
g = {'__name__': 'v3'}
exec(compile(head, 'v2head', 'exec'), g)
g['src'] = g['swap'](g['src'], "        if act == 'bend':\n            w", "        if act == 'bend' and False:\n            w")
g['src'] = g['swap'](g['src'], "            if b['who'] == cid or b['speaker'] == cid:\n                emo = b['emotion']\n            else:\n                emo = b['emotion'] if b['emotion'] in ('surprised', 'happy') else 'neutral'\n", "            emo = EMO(cid, b, f)\n")
g['src'] = g['swap'](g['src'], "            for kind, key in face['brows'].items():\n                key.value = weights[kind]\n", "            for kind, key in face['brows'].items():\n                key.slider_max = 1.6\n                key.value = weights[kind] * 1.35\n")
exec(compile(mark + tail.split("ns['HOOK'] = hook")[0], 'v2tail', 'exec'), g)
ns = g['ns']
log, upd, smooth = ns['log'], ns['upd'], ns['smooth']

SEQ = {'neutral': ('neutral', 'surprised', 'neutral', 'happy'), 'happy': ('happy', 'surprised', 'happy', 'neutral'), 'sad': ('surprised', 'sad', 'neutral', 'sad'), 'surprised': ('surprised', 'neutral', 'surprised', 'happy'), 'angry': ('angry', 'surprised', 'angry', 'neutral')}

def EMO(cid, b, f):
    k = int((f - b['start']) / 22.0)
    if b['who'] == cid or b['speaker'] == cid:
        seq = b.get('emotions') or SEQ.get(b['emotion'], SEQ['neutral'])
        return seq[k % len(seq)]
    return ('neutral', 'surprised', 'neutral', 'happy')[(k + 1) % 4]

PILES = ((-3.2, 2.6, 1.0), (-1.4, 3.4, 0.8), (1.6, 3.0, 0.9), (3.4, 2.2, 1.1), (0.0, 4.6, 1.4), (-2.6, 0.8, 0.6), (2.7, 0.4, 0.6))

def hook3(L):
    beats, FR, chars, hero, F, S, sc = L['beats'], L['FR'], L['chars'], L['hero'], L['F'], L['S'], L['sc']
    terr, H0, found, hf, gf, co, aim, cam = L['terr'], L['H0'], L['found'], L['hat_flower'], L['ground_flower'], L['co'], L['aim'], L['cam']
    byid = {c['id']: c for c in chars}
    rnd = random.Random(9)

    def beat_of(f):
        for i, b in enumerate(beats):
            if b['start'] <= f < b['start'] + b['frames']:
                return i
        return len(beats) - 1

    def frames(i):
        return [f for f in FR if beat_of(f) == i]

    def prog(i, f):
        return (f - beats[i]['start']) / float(beats[i]['frames'])

    def goto(f):
        sc.frame_set(f)
        upd()

    def bone(ch, r):
        return ch['arm'].matrix_world @ ch['arm'].pose.bones[ch['rm'][r]].head

    def rotate(arm, name, q, f):
        upd()
        pb = arm.pose.bones[name]
        R = arm.matrix_world.to_quaternion()
        loc, rot, sca = pb.matrix.copy().decompose()
        pb.matrix = Matrix.LocRotScale(loc, R.inverted() @ q @ R @ rot, sca)
        pb.keyframe_insert('rotation_quaternion', frame=f)
        upd()

    def point(ch, r, child, direction, f):
        upd()
        cur = bone(ch, child) - bone(ch, r)
        rotate(ch['arm'], ch['rm'][r], cur.rotation_difference(direction), f)

    def solve(root, target, l1, l2, pole):
        u = target - root
        d = min(max(u.length, abs(l1 - l2) + 0.001), l1 + l2 - 0.001)
        u.normalize()
        a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        pv = pole - u * pole.dot(u)
        pv.normalize()
        return root + u * a + pv * math.sqrt(max(0.0, l1 * l1 - a * a))

    def limb(ch, a, b, c, target, pole, f):
        upd()
        l1 = (bone(ch, b) - bone(ch, a)).length
        l2 = (bone(ch, c) - bone(ch, b)).length
        mid = solve(bone(ch, a), target, l1, l2, pole)
        point(ch, a, b, mid - bone(ch, a), f)
        point(ch, b, c, target - bone(ch, b), f)

    def heading(ch):
        yaw = Matrix.Rotation(ch['root'].rotation_euler.z, 3, 'Z')
        fwd = yaw @ F
        right = yaw @ (ch['head']['uarmr'] - ch['head']['uarml'])
        right.z = 0
        return fwd, right.normalized()

    goto(frames(found)[0])
    fwd, right = heading(hero)
    spot = hero['root'].matrix_world.translation + fwd * 0.45 + right * 0.18
    spot.z = terr(spot) + 0.01
    L['flower_spot'] = spot
    for f in FR:
        if beat_of(f) < found:
            gf.location = spot
            gf.scale = (2.2, 2.2, 2.2)
            gf.keyframe_insert('location', frame=f)
            gf.keyframe_insert('scale', frame=f)

    piles = [(H0 - F * y + S * x, 0.75 * s, 0.56 * s) for x, y, s in PILES]
    tops = {}
    for i, b in enumerate(beats):
        if b['scene'] == 'hall' and b['action'] == 'bend':
            goto(frames(i)[0])
            first = hero['root'].matrix_world.translation
            tops[i] = Vector((first.x, first.y, 0)) + F * 0.5
            piles.append((tops[i], 0.3, 0.16))

    def surface(scene, p):
        if scene != 'hall':
            return terr(p)
        z = 0.0
        for c, R, Hh in piles:
            r = math.hypot(p.x - c.x, p.y - c.y)
            if r < R:
                z = max(z, Hh * (1 - r / R) * 0.85)
        return z

    grab_error = None
    for i, b in enumerate(beats):
        if b['action'] != 'bend':
            continue
        ch = byid[b['who']]
        h = ch['cfg'].get('height', 1.0)
        for f in frames(i):
            p = prog(i, f)
            goto(f)
            fwd, right = heading(ch)
            ankles = {s: bone(ch, 'foot' + s) for s in 'lr'}
            feet = {s: ch['arm'].pose.bones[ch['rm']['foot' + s]].matrix.to_quaternion() for s in 'lr'}
            picking = i == found
            if picking:
                bend = smooth(p / 0.3) if p < 0.45 else 1 - smooth((p - 0.45) / 0.3)
                grab = spot + Z * 0.13
            else:
                bend = smooth(p / 0.25) if p < 0.72 else 1 - smooth((p - 0.72) / 0.28)
                grab = tops.get(i, spot) + Z * 0.2
            arm = ch['arm']
            pb = arm.pose.bones[ch['rm']['pelvis']]
            M = pb.matrix.copy()
            M.translation = M.translation + arm.matrix_world.to_3x3().inverted() @ (-Z * 0.45 * bend * h)
            pb.matrix = M
            pb.keyframe_insert('location', frame=f)
            pb.keyframe_insert('rotation_quaternion', frame=f)
            axis = Z.cross(fwd).normalized()
            for r, amt in (('spine1', 0.3), ('spine2', 0.4), ('spine3', 0.42), ('neck', -0.2)):
                rotate(arm, ch['rm'][r], Matrix.Rotation(amt * bend, 3, axis).to_quaternion(), f)
            for s in 'lr':
                limb(ch, 'thigh' + s, 'shin' + s, 'foot' + s, ankles[s], fwd, f)
                foot = arm.pose.bones[ch['rm']['foot' + s]]
                loc, rot, sca = foot.matrix.copy().decompose()
                foot.matrix = Matrix.LocRotScale(loc, feet[s], sca)
                foot.keyframe_insert('rotation_quaternion', frame=f)
            upd()
            rest = bone(ch, 'handr')
            hat = hf.matrix_world.translation + Z * 0.02
            hip = bone(ch, 'pelvis') + fwd * 0.16 + right * 0.18
            if picking:
                if p < 0.3:
                    goal = rest.lerp(grab, smooth(p / 0.3))
                elif p < 0.45:
                    goal = grab
                elif p < 0.75:
                    x = smooth((p - 0.45) / 0.3)
                    goal = grab.lerp(hat, x) + fwd * 0.16 * math.sin(math.pi * x)
                elif p < 0.84:
                    goal = hat
                else:
                    goal = hat.lerp(rest, smooth((p - 0.84) / 0.16))
            else:
                keys = ((0.0, rest), (0.25, grab), (0.38, grab), (0.5, hip), (0.64, grab), (0.72, grab), (0.86, hip), (1.0, rest))
                goal = rest
                for (t0, a0), (t1, a1) in zip(keys, keys[1:]):
                    if t0 <= p <= t1:
                        goal = a0.lerp(a1, smooth((p - t0) / (t1 - t0)))
                        break
            limb(ch, 'uarmr', 'farmr', 'handr', goal, right * 0.8 - fwd * 0.6 - Z * 0.3, f)
            if picking and 0.33 <= p <= 0.43:
                err = (bone(ch, 'handr') - grab).length
                grab_error = err if grab_error is None else min(grab_error, err)
    log('GRAB hand missed the flower by cm', None if grab_error is None else round(grab_error * 100, 1))

    soles = {}
    for ch in chars:
        body = [o for o in ch['arm'].children_recursive if o.type == 'MESH' and len(o.data.materials) >= 14][0]
        names = [x.name.lower() for x in body.vertex_groups]
        idx = [v.index for v in body.data.vertices if v.groups and any(t in names[max(v.groups, key=lambda q: q.weight).group] for t in ('foot', 'ball'))]
        soles[ch['id']] = (body, idx[::2])
    worst = 0.0
    for f in FR:
        goto(f)
        b = beats[beat_of(f)]
        dg = bpy.context.evaluated_depsgraph_get()
        lifts = []
        for ch in chars:
            root = ch['root']
            if root.scale.x < 0.1:
                continue
            body, idx = soles[ch['id']]
            ev = body.evaluated_get(dg)
            M = ev.matrix_world
            lift = max(surface(b['scene'], q) - q.z for q in (M @ ev.data.vertices[n].co for n in idx))
            if b['action'] == 'run':
                lift = max(lift, 0.0)
            lifts.append((root, lift))
        for root, lift in lifts:
            worst = max(worst, lift)
            loc = root.location.copy()
            loc.z += lift
            root.location = loc
            root.keyframe_insert('location', frame=f)
    log('FEET worst sink corrected cm', round(worst * 100, 1))

    g['hook'](L)

    for f in frames(found):
        p = prog(found, f)
        goto(f)
        fwd, right = heading(hero)
        if p < 0.4:
            where, size, hat = spot, 2.2, 0
        elif p < 0.76:
            hand = bone(hero, 'handr')
            where, size, hat = hand + (hand - bone(hero, 'farmr')).normalized() * 0.09, 1.4, 0
        else:
            where, size, hat = spot, 0, 1
        gf.location = where
        gf.rotation_euler = (0, 0, 0)
        gf.scale = (size, size, size)
        for path in ('location', 'rotation_euler', 'scale'):
            gf.keyframe_insert(path, frame=f)
        hf.scale = (hat, hat, hat)
        hf.keyframe_insert('scale', frame=f)
        if p < 0.76:
            side = Z.cross(fwd)
            if side.dot(F) < 0:
                side = -side
            base = hero['root'].matrix_world.translation
            if 0.18 <= p < 0.42:
                tgt = spot + Z * 0.2
                pos = tgt + side * 1.1 + fwd * 0.7 + Z * 0.45
            else:
                tgt = base + fwd * 0.3 + Z * 0.75
                pos = tgt + side * 2.4 + fwd * 1.1 + Z * 0.45
            co.location = pos
            aim.location = tgt
            cam.lens = 55
            co.keyframe_insert('location', frame=f)
            aim.keyframe_insert('location', frame=f)
            cam.keyframe_insert('lens', frame=f)

    steps, last = [], {}
    for f in FR:
        i = beat_of(f)
        b = beats[i]
        if b['scene'] != 'hall':
            last = {}
            continue
        goto(f)
        for ch in chars:
            if ch['root'].scale.x < 0.1:
                continue
            for s in 'lr':
                q = bone(ch, 'toe' + s)
                down = q.z - surface('hall', q) < 0.07
                if down and last.get((ch['id'], s)) is False:
                    steps.append((f, q.copy()))
                last[(ch['id'], s)] = down
        if b['action'] == 'bend' and f in frames(i):
            p = prog(i, f)
            for at in (0.3, 0.66):
                if abs(p - at) < 1.0 / b['frames']:
                    steps.append((f, bone(byid[b['who']], 'handr')))
    coins = [o for o in sc.collection.objects if o.type == 'MESH' and o.animation_data is None and o.scale.z < 0.01 and o.data.materials and o.data.materials[0] and o.data.materials[0].name.split('.')[0] in ('coin', 'coins2')]
    moved = 0
    for o in coins:
        P0, R0 = o.location.copy(), o.rotation_euler.copy()
        near = [(f0, q) for f0, q in steps if math.hypot(P0.x - q.x, P0.y - q.y) < 0.6][:6]
        if not near:
            continue
        moved += 1
        window = [f for f in FR if near[0][0] - 3 <= f <= near[-1][0] + 26]
        for f in window:
            off = Vector((0, 0, 0))
            for f0, q in near:
                t = (f - f0) / 24.0
                if t < 0:
                    continue
                d = Vector((P0.x - q.x, P0.y - q.y, 0))
                r = d.length
                k = 1 - r / 0.6
                if t <= 1 and t * 2.6 >= r:
                    off.z += 0.15 * k * max(0.0, math.exp(-3.0 * t) * math.sin(2 * math.pi * (2.2 * t - 1.8 * r)))
                if r > 0.001:
                    off += d.normalized() * 0.06 * k * min(1.0, t * 5)
            o.location = P0 + off
            o.rotation_euler = (R0.x + off.z * 14, R0.y + off.z * 9, R0.z)
            o.keyframe_insert('location', frame=f)
            o.keyframe_insert('rotation_euler', frame=f)
    splashes = 0
    if coins:
        mesh = coins[0].data
        for f0, q in steps[:30]:
            if not any(math.hypot(o.location.x - q.x, o.location.y - q.y) < 0.4 for o in coins):
                continue
            splashes += 1
            for n in range(7):
                o = bpy.data.objects.new('splash', mesh)
                sc.collection.objects.link(o)
                a = rnd.random() * 6.28
                out = Vector((math.cos(a), math.sin(a), 0)) * rnd.uniform(0.12, 0.34)
                up = rnd.uniform(0.12, 0.34)
                for f in FR:
                    x = (f - f0) / 13.0
                    if -0.2 <= x <= 1.2:
                        live = 0 <= x <= 1
                        o.location = q + out * max(0.0, min(1.0, x)) + Z * (4 * up * x * (1 - x) if live else 0)
                        o.rotation_euler = (x * 9, x * 7, n)
                        o.scale = (0.045, 0.045, 0.007) if live else (0, 0, 0)
                        for path in ('location', 'rotation_euler', 'scale'):
                            o.keyframe_insert(path, frame=f)
    log('COINS steps', len(steps), 'rippled', moved, 'splashes', splashes)

ns['EMO'] = EMO
ns['HOOK'] = hook3
try:
    ns['main']()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
