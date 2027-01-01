import bpy, os, glob
import addon_utils

addon_utils.enable('io_scene_fbx', default_set=True)
addon_utils.enable('io_scene_gltf2', default_set=True)

def out(*a):
    print('PROBE', *a, flush=True)

base = os.getcwd()

def clear():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)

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

for f in sorted(glob.glob(os.path.join(base, 'vendor/animations/ual1', '*.glb')) + glob.glob(os.path.join(base, 'vendor/animations/ual2', '*.glb'))):
    clear()
    bpy.ops.import_scene.gltf(filepath=f)
    describe(os.path.basename(f))

out('DONE')
