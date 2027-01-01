import bpy, os, glob

def out(*a):
    print('PROBE', *a, flush=True)

base = os.getcwd()
out('CWD', base)
for d in ['vendor/characters/ubc', 'vendor/animations/ual1', 'vendor/animations/ual2']:
    p = os.path.join(base, d)
    out('DIR', d, sorted(os.listdir(p)) if os.path.isdir(p) else 'MISSING')

def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)

def describe(tag):
    for a in [o for o in bpy.data.objects if o.type == 'ARMATURE']:
        names = [b.name for b in a.data.bones]
        out(tag, 'ARMATURE', a.name, 'bones', len(names))
        out(tag, 'BONES', ' '.join(names))
    for m in [o for o in bpy.data.objects if o.type == 'MESH']:
        sk = m.data.shape_keys
        keys = [k.name for k in sk.key_blocks] if sk else []
        out(tag, 'MESH', m.name, 'verts', len(m.data.vertices), 'shape_keys', len(keys), ' '.join(keys)[:800])
    out(tag, 'ACTIONS', ' '.join(a.name for a in bpy.data.actions))

clear()
ubc = os.path.join(base, 'vendor/characters/ubc/Superhero_Male_FullBody.fbx')
if os.path.exists(ubc):
    bpy.ops.import_scene.fbx(filepath=ubc)
    describe('UBC')
else:
    out('UBC MISSING')

for lib in ['vendor/animations/ual1', 'vendor/animations/ual2']:
    for f in sorted(glob.glob(os.path.join(base, lib, '*.glb'))):
        clear()
        bpy.ops.import_scene.gltf(filepath=f)
        describe(os.path.basename(f))
