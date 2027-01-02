import bpy, os, math, json, traceback
from mathutils import Vector, Matrix

BASE = os.getcwd()
code = open(os.path.join(BASE, 'studio', 'engine.py')).read()
lib = {'__name__': 'engine_lib'}
exec(compile(code[:code.rfind(chr(10) + 'try:')], 'engine_lib', 'exec'), lib)
fr = {}
exec(compile(open(os.path.join(BASE, 'studio', 'face_rig.py')).read(), 'face_rig', 'exec'), fr)
lib['make_face'] = fr['wrap_make_face'](lib, lib['make_face'])
log = lib['log']

def flat(col):
    return lib['shader']('flat', col, 1.0, False)

def main():
    sc = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    spec = json.load(open(os.path.join(BASE, 'shots', 'story_spec.json')))
    ch = lib['make_character'](spec['characters'][0], lib['outline_material']())
    arm, F = ch['arm'], ch['F']
    body = [o for o in arm.children_recursive if o.type == 'MESH' and len(o.data.materials) >= 14][0]
    for o in arm.children_recursive:
        for m in list(o.modifiers):
            if m.type == 'SOLIDIFY':
                o.modifiers.remove(m)
    skin = flat((0.6, 0.35, 0.22))
    for i in (0, 1, 2, 3, 8):
        body.data.materials[i] = skin
    body.data.materials[9] = flat((0.35, 0.02, 0.02))
    bpy.data.objects['teeth'].data.materials[0] = flat((0.9, 0.9, 0.85))
    bpy.data.objects['tongue'].data.materials[0] = flat((0.7, 0.04, 0.2))
    lib['upd']()
    aim_at = bpy.data.objects['cavity'].matrix_world.translation.copy() + Vector((0, 0, 0.012))
    world = bpy.data.worlds.new('w')
    sc.world = world
    world.use_nodes = True
    world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.05, 0.1, 0.9, 1)
    cam = bpy.data.cameras.new('c')
    cam.type = 'ORTHO'
    cam.ortho_scale = 0.15
    co = bpy.data.objects.new('c', cam)
    sc.collection.objects.link(co)
    sc.camera = co
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 4
    sc.cycles.use_denoising = False
    sc.cycles.filter_width = 0.6
    sc.render.resolution_x = 48
    sc.render.resolution_y = 48
    sc.view_settings.view_transform = 'Standard'
    keys = ch['face']['mouth']
    for view, ang in (('FRONT', 0.0), ('SIDE45', 0.8)):
        d = Matrix.Rotation(ang, 3, 'Z') @ F
        co.location = aim_at + d * 0.6
        co.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
        for state in ('closed', 'talk', 'ooh', 'happy'):
            for kind, ks in keys.items():
                ks[0].value = 1.0 if kind == state else 0.0
            path = os.path.join('/tmp', view + state + '.png')
            sc.render.filepath = path
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(path)
            px = list(img.pixels)
            log('VIEW', view, state)
            for row in range(8, 46, 2):
                y = 47 - row
                line = ''
                for x in range(4, 44):
                    i = (y * 48 + x) * 4
                    r, g, b = px[i], px[i + 1], px[i + 2]
                    if b > r + 0.2:
                        line += ' '
                    elif r < 0.2 and g < 0.2:
                        line += '#'
                    elif r > 0.8 and g > 0.8:
                        line += 'W'
                    elif r > 0.4 and g < 0.33:
                        line += 'T' if b > g * 1.3 + 0.05 else 'L'
                    elif r > g > b and g > 0.4:
                        line += '.'
                    else:
                        line += 'o'
                log('|' + line + '|')

try:
    main()
except Exception:
    for line in traceback.format_exc().splitlines():
        log('ERR', line)
