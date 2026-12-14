"""Headless Blender: describe rigs/animations in model files so retargeting can be planned.

blender -b --factory-startup --python studio/inspect_glb.py -- <out.json> <file> [<file> ...]
or  ... -- <out.json> @listfile     (one path per line; paths may contain spaces)
Handles .glb/.gltf/.fbx (armatures, bones, meshes, actions) and .bvh (skeleton + frames).
"""
import json
import os
import sys
import traceback

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
out_path, files = argv[0], argv[1:]
if len(files) == 1 and files[0].startswith("@"):
    files = [l.rstrip("\n") for l in open(files[0][1:]) if l.strip()]
report = {}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


for path in files:
    entry = {"size_kb": round(os.path.getsize(path) / 1024)}
    try:
        reset()
        scene = bpy.context.scene
        ext = os.path.splitext(path)[1].lower()
        if ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=path)
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=path)
        elif ext == ".bvh":
            bpy.ops.import_anim.bvh(filepath=path, update_scene_fps=True, update_scene_duration=True)
        else:
            raise RuntimeError("unsupported type " + ext)
        fps = scene.render.fps / scene.render.fps_base
        arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
        entry["armatures"] = len(arms)
        entry["meshes"] = [o.name for o in bpy.data.objects if o.type == "MESH"][:12]
        if arms:
            a = arms[0]
            names = [b.name for b in a.data.bones]
            entry["bones"] = len(names)
            entry["bone_names"] = names[:90]
            h = max((a.matrix_world @ b.head_local).z for b in a.data.bones)
            entry["rig_height_m"] = round(h, 3)
        acts = list(bpy.data.actions)
        entry["scene_fps"] = fps
        entry["actions"] = {x.name: round((x.frame_range[1] - x.frame_range[0]) / fps, 2) for x in acts}
        entry["n_actions"] = len(acts)
    except Exception as e:  # noqa: BLE001
        entry["error"] = repr(e)[:200]
        entry["trace"] = traceback.format_exc()[-600:]
    report[path] = entry

with open(out_path, "w") as f:
    json.dump(report, f, indent=1)
print("inspected", len(report), "files")
