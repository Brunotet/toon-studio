"""The studio renderer (runs inside headless Blender).

shots.json (the brain's output) + timing.json (the voice) -> cel-shaded PNG frames at 12 drawings/s.

  blender -b --factory-startup --python studio/render.py -- shots.json timing.json out_dir
          [--vendor vendor] [--w 540] [--h 960] [--samples 12] [--only b01,b02] [--fps 12] [--seed 7]

Per beat: build that beat's set (procedural), place the cast, pick animation clips by semantic tag, retarget them
onto each character, animate a camera (push-in / orbit / crane / handheld ...), and render.
Everything not found degrades gracefully: missing clip -> idle, missing hair -> bald.
"""
import argparse
import json
import math
import random
import re
import sys
import time
import traceback
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import retarget as RT  # noqa: E402
import scene_lib as L  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("shots")
ap.add_argument("timing")
ap.add_argument("out")
ap.add_argument("--vendor", default="vendor")
ap.add_argument("--w", type=int, default=540)
ap.add_argument("--h", type=int, default=960)
ap.add_argument("--samples", type=int, default=12)
ap.add_argument("--fps", type=int, default=12)
ap.add_argument("--only", default="")
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--char-glb", default="", help="test mode: comma list of GLB/FBX paths used as cast instead of UBC")
ap.add_argument("--lib-extra", default="", help="extra GLB files whose actions join the clip library")
A = ap.parse_args(argv)
OUT = Path(A.out)
OUT.mkdir(parents=True, exist_ok=True)
VENDOR = Path(A.vendor)
SCENE = None
LOG = {"beats": {}, "cast": {}, "clips": {}, "warnings": []}
FPS_ANIM = 24


def warn(msg):
    LOG["warnings"].append(msg)
    print("WARN", msg, flush=True)


def save_log():
    (OUT / "render_log.json").write_text(json.dumps(LOG, indent=1, default=str))


# ===================================================================== clip library (semantic tag -> real clip)
TAG_HINTS = {
    "idle": ["Idle_Loop", "Idle"], "idle_talk": ["Idle_Talking_Loop", "Idle_Loop"], "talk": ["Idle_Talking_Loop", "Idle_Loop"],
    "walk": ["Walk_Loop", "Walk_Formal_Loop", "Walk"], "run": ["Sprint_Loop", "Jog_Fwd_Loop", "Run"],
    "beckon": ["Interact", "Idle_Rail_Call", "Wave"], "discover": ["Interact", "Idle_Torch_Loop", "Idle_Loop"],
    "hand_to_head": ["Interact", "Idle_Talking_Loop", "Idle_Loop"], "collect": ["PickUp_Table", "Farm_Harvest", "Consume", "Interact"],
    "surprise": ["Hit_Chest", "Hit_Knockback", "Idle_Loop"], "flinch": ["Hit_Head", "Hit_Chest", "Idle_Loop"],
    "realize": ["Idle_No_Loop", "Idle_FoldArms_Loop", "Idle_Loop"], "sad": ["Idle_FoldArms_Loop", "Sitting_Idle_Loop", "Idle_Loop"],
    "laugh": ["Idle_Talking_Loop", "Dance_Loop"], "look_around": ["Idle_Torch_Loop", "Idle_Lantern_Loop", "Idle_Loop"],
    "sit": ["Sitting_Idle_Loop", "Sitting_Enter"], "attack": ["Sword_Attack", "Punch_Jab"], "dance": ["Dance_Loop"],
}
LOCOMOTION = {"walk": 1.25, "run": 3.4}
LOOPING = re.compile(r"loop|idle|walk|run|sprint|jog|dance", re.I)


class ClipLib:
    def __init__(self):
        self.sources = []  # (armature obj, roles, [actions])

    def add_file(self, path):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(path)) if str(path).lower().endswith((".glb", ".gltf")) else bpy.ops.import_scene.fbx(filepath=str(path))
        new = [o for o in bpy.data.objects if o not in before]
        arms = [o for o in new if o.type == "ARMATURE"]
        if not arms:
            return
        arm = arms[0]
        mine = [a for a in bpy.data.actions if a.name not in {x.name for _, _, aa in self.sources for x in aa}]
        for o in new:
            o.hide_render = True
            if o.type == "MESH":
                o.hide_viewport = True
        roles = RT.detect_roles(arm)
        self.sources.append((arm, roles, mine))
        LOG["clips"][str(path)] = [a.name for a in mine][:80]
        LOG.setdefault("src_roles", {})[str(path)] = {"n": len(roles), "roles": roles, "bones": [b.name for b in arm.data.bones][:70]}

    def pick(self, tag):
        """-> (arm, roles, action): exact name first, then prefix, then substring (never crouch/sit/swim by accident)."""
        hints = TAG_HINTS.get(tag, TAG_HINTS["idle"]) + TAG_HINTS["idle"]

        def base(n):
            return re.sub(r"(_Rig|_Armature)$", "", re.sub(r"\.\d+$", "", n))

        for hint in hints:
            h = hint.lower()
            best = None
            for arm, roles, acts in self.sources:
                if len(roles) < 18:
                    continue  # cannot map this skeleton reliably
                for a in acts:
                    if "_RM" in a.name or "TPose" in a.name:
                        continue
                    bn = base(a.name).lower()
                    if bn == h:
                        score = 0
                    elif bn.startswith(h):
                        score = 1
                    elif h in bn and not re.match(r"(crouch|sitting|swim|zombie|pistol|sword|shield|death|driving)", bn):
                        score = 2
                    else:
                        continue
                    if best is None or score < best[0]:
                        best = (score, arm, roles, a)
            if best:
                return best[1], best[2], best[3]
        return None


# ===================================================================== characters
def facing_yaw(arm, roles):
    """Yaw (radians, 0 = +X) of the direction an armature faces at rest, from foot -> toe/ball."""
    a, b = roles.get("foot_L"), roles.get("toe_L")
    if a and b:
        v = (arm.matrix_world @ arm.data.bones[b].head_local) - (arm.matrix_world @ arm.data.bones[a].head_local)
        if abs(v.x) + abs(v.y) > 1e-4:
            return math.atan2(v.y, v.x)
    return -math.pi / 2


def yaw_rotate(arr, d):
    c, s_ = math.cos(d), math.sin(d)
    R = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1]])
    return arr @ R.T


def toonify_obj(obj, tint=None):
    for slot in obj.material_slots:
        m = slot.material
        if not m or not m.use_nodes:
            continue
        nt = m.node_tree
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        pr = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not out or not pr or any(n.bl_idname == "ShaderNodeBsdfToon" for n in nt.nodes):
            continue
        toon = nt.nodes.new("ShaderNodeBsdfToon")
        toon.component = "DIFFUSE"
        toon.inputs["Size"].default_value = 0.6
        toon.inputs["Smooth"].default_value = 0.06
        bc = pr.inputs["Base Color"]
        if tint is not None:
            toon.inputs["Color"].default_value = (*tint, 1.0)
        elif bc.is_linked:
            nt.links.new(bc.links[0].from_socket, toon.inputs["Color"])
        else:
            toon.inputs["Color"].default_value = bc.default_value
        nt.links.new(toon.outputs["BSDF"], out.inputs["Surface"])


PALETTE = {
    "skin": [(0.93, 0.74, 0.60), (0.80, 0.58, 0.42), (0.62, 0.42, 0.30), (0.45, 0.30, 0.22)],
    "hair": [(0.18, 0.11, 0.07), (0.45, 0.32, 0.18), (0.75, 0.72, 0.70), (0.55, 0.20, 0.10)],
}


def import_any(path):
    before = set(bpy.data.objects)
    p = str(path)
    if p.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=p)
    else:
        bpy.ops.import_scene.fbx(filepath=p)
    return [o for o in bpy.data.objects if o not in before]


class Character:
    def __init__(self, cid, spec, rng):
        self.id, self.spec = cid, spec
        objs = import_any(spec["file"])
        arms = [o for o in objs if o.type == "ARMATURE"]
        if not arms:
            raise RuntimeError("no armature in " + spec["file"])
        self.arm = arms[0]
        self.meshes = [o for o in objs if o.type == "MESH"]
        # modular hair / beard: skinned to the same skeleton -> re-point their armature modifier at ours
        for extra in spec.get("attach", []):
            try:
                eo = import_any(extra)
                for o in eo:
                    if o.type == "MESH":
                        for md in o.modifiers:
                            if md.type == "ARMATURE":
                                md.object = self.arm
                        o.parent = self.arm
                        self.meshes.append(o)
                for o in eo:
                    if o.type == "ARMATURE":
                        bpy.data.objects.remove(o, do_unlink=True)
            except Exception as e:  # noqa: BLE001
                warn(f"attach {extra}: {e!r}")
        self.roles = RT.detect_roles(self.arm)
        skin = spec.get("skin", rng.choice(PALETTE["skin"]))
        hair = spec.get("hair_color", rng.choice(PALETTE["hair"]))
        cloth = spec.get("cloth", (0.5, 0.35, 0.2))
        pants = spec.get("pants", tuple(c * 0.62 for c in cloth))
        zones = {"skin": skin, "shirt": cloth, "pants": pants, "boots": (0.12, 0.09, 0.07)}
        for m in self.meshes:
            nm = m.name.lower()
            if "eyebrow" in nm or "hair" in nm or "beard" in nm:
                toonify_obj(m, tint=hair)
            elif "eye" in nm:
                toonify_obj(m, tint=(0.07, 0.05, 0.04))
            else:
                if not self._zone_paint(m, zones):
                    toonify_obj(m, tint=None)
                    self._recolor_body(m, skin, cloth)
            m.hide_render = False
        self.arm.hide_render = True
        self.height = max((self.arm.matrix_world @ b.head_local).z for b in self.arm.data.bones)
        self.scale = spec.get("scale", 1.0)
        self.root = bpy.data.objects.new(f"{cid}_root", None)
        bpy.context.scene.collection.objects.link(self.root)
        self.arm.parent = self.root
        self.root.scale = (self.scale,) * 3
        self.accessories = []
        LOG["cast"][cid] = {"file": spec["file"], "roles": len(self.roles), "meshes": [m.name for m in self.meshes],
                            "materials": sorted({s.material.name for m in self.meshes for s in m.material_slots if s.material})}

    def _zone_paint(self, mesh, zones):
        """Colour the body by dominant bone weight: shirt / trousers / boots / skin. Returns False if it cannot."""
        try:
            zone_of = {"hips": "pants", "spine1": "shirt", "spine2": "shirt", "spine3": "shirt", "clav_L": "shirt", "clav_R": "shirt",
                       "uparm_L": "shirt", "uparm_R": "shirt", "thigh_L": "pants", "thigh_R": "pants", "shin_L": "pants",
                       "shin_R": "pants", "foot_L": "boots", "foot_R": "boots", "toe_L": "boots", "toe_R": "boots"}
            bone_zone = {self.roles[r]: z for r, z in zone_of.items() if r in self.roles}
            me = mesh.data
            names = {vg.index: vg.name for vg in mesh.vertex_groups}
            if not names:
                return False
            data = []
            for v in me.vertices:
                best, bw = None, 0.0
                for g in v.groups:
                    if g.weight > bw:
                        bw, best = g.weight, names.get(g.group)
                data.extend((*zones[bone_zone.get(best, "skin")], 1.0))
            for attr in list(me.color_attributes):
                me.color_attributes.remove(attr)
            ca = me.color_attributes.new("Zone", "FLOAT_COLOR", "POINT")
            ca.data.foreach_set("color", data)
            mat = bpy.data.materials.new(f"{self.id}_zones")
            mat.use_nodes = True
            nt = mat.node_tree
            nt.nodes.clear()
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            toon = nt.nodes.new("ShaderNodeBsdfToon")
            toon.inputs["Size"].default_value = 0.6
            toon.inputs["Smooth"].default_value = 0.06
            at = nt.nodes.new("ShaderNodeAttribute")
            at.attribute_name = "Zone"
            nt.links.new(at.outputs["Color"], toon.inputs["Color"])
            nt.links.new(toon.outputs["BSDF"], out.inputs["Surface"])
            me.materials.clear()
            me.materials.append(mat)
            return True
        except Exception as e:  # noqa: BLE001
            warn(f"zone paint {mesh.name}: {e!r}")
            return False

    def _recolor_body(self, mesh, skin, cloth):
        for slot in mesh.material_slots:
            m = slot.material
            if not m or not m.use_nodes:
                continue
            lname = m.name.lower()
            col = skin if re.search(r"skin|body|face|head|hand", lname) else (cloth if re.search(r"suit|cloth|shirt|pant|costume|cape|belt|boot|shoe", lname) else None)
            if col is None:
                continue
            for n in m.node_tree.nodes:
                if n.bl_idname == "ShaderNodeBsdfToon":
                    for l in list(m.node_tree.links):
                        if l.to_node is n and l.to_socket.name == "Color":
                            m.node_tree.links.remove(l)
                    n.inputs["Color"].default_value = (*col, 1.0)

    def forward_yaw(self):
        """Rest facing of the rig, independent of the character's current placement."""
        rot = tuple(self.root.rotation_euler)
        self.root.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
        y = facing_yaw(self.arm, self.roles)
        self.root.rotation_euler = rot
        return y

    def place(self, loc, face_yaw):
        """Put the character at `loc` (x, y, z=ground) facing `face_yaw` (world yaw, 0 = +X)."""
        self.root.location = loc
        self.root.rotation_euler = (0, 0, face_yaw - self.forward_yaw())

    def clear_anim(self):
        if self.arm.animation_data:
            self.arm.animation_data_clear()
        for pb in self.arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.location = (0, 0, 0)

    def animate(self, lib, tag, n_frames, hold_last=True):
        """Bake `tag` for n_frames (24 fps) starting at frame 1; returns info dict."""
        self.clear_anim()
        pick = lib.pick(tag)
        if not pick:
            warn(f"no clip for {tag}")
            return {"tag": tag, "clip": None}
        src, roles_src, act = pick
        f0, f1 = act.frame_range
        frames_src = np.arange(f0, f1 + 1e-6, 1.0)
        dirs, hips, h = RT.dirs_from_action(src, act, frames_src, roles_src)
        n_src = len(frames_src)
        dy = self.forward_yaw() - facing_yaw(src, roles_src)
        if abs(dy) > 1e-3:
            dirs = {r: yaw_rotate(v, dy) for r, v in dirs.items()}
            hips = yaw_rotate(hips, dy)
        looping = bool(LOOPING.search(act.name))
        idx = np.arange(n_frames)
        idx = idx % n_src if looping else np.minimum(idx, n_src - 1)
        d2 = {r: v[idx] for r, v in dirs.items()}
        hips2 = hips[idx]
        RT.bake(self.arm, d2, hips2, h, f"{self.id}_{tag}", self.roles, frame0=1, root="inplace")
        diag = {"src_roles": len(roles_src), "dir_roles": len(dirs),
                "src_motion": round(float(np.linalg.norm(dirs["uparm_L"][-1] - dirs["uparm_L"][0])), 3) if "uparm_L" in dirs else None}
        try:
            sc0 = bpy.context.scene
            hn = self.roles.get("hand_L", self.roles["head"])

            def hand_at(fr):
                sc0.frame_set(fr)
                bpy.context.view_layer.update()
                ev = self.arm.evaluated_get(bpy.context.evaluated_depsgraph_get())
                return np.array((ev.matrix_world @ ev.pose.bones[hn].head))

            p0, p1 = hand_at(1), hand_at(max(2, n_frames // 2))
            diag["pose_delta"] = round(float(np.linalg.norm(p1 - p0)), 4)
            diag["fcurves"] = len(self.arm.animation_data.action.fcurves)
            diag["pose_position"] = self.arm.data.pose_position
            diag["modifiers"] = {m.name: [(md.type, md.object.name if getattr(md, "object", None) else None) for md in m.modifiers] for m in self.meshes[:3]}
        except Exception as e:  # noqa: BLE001
            diag["diag_error"] = repr(e)[:120]
        return {"tag": tag, "clip": act.name, "src_frames": n_src, "looping": looping, **diag}


# ===================================================================== sets
def build_set(name, rng, props):
    """Create the procedural set for a beat. Returns (objects created, info dict)."""
    before = set(bpy.data.objects)
    info = {"name": name}
    if name in ("mountain meadow", "neutral outdoors", "forest", "village", "water"):
        L.sky()
        L.meadow(rng)
        n_sheep = 9 if "sheep" in props else 0
        for i in range(n_sheep):
            a = rng.uniform(0, math.tau)
            r = rng.uniform(3.0, 9.0)
            L.sheep(rng, (math.cos(a) * r, math.sin(a) * r + 2, 0), rng.uniform(0, math.tau))
        for i in range(10):
            L.tree(rng, (rng.uniform(-24, 24), rng.uniform(12, 34), 0))
        info["light"] = [("key", 3.0, (math.radians(48), 0, math.radians(32)), True), ("fill", 1.9, (math.radians(65), 0, math.radians(-120)), False)]
    elif name in ("treasure hall", "castle", "house interior"):
        w = bpy.data.worlds.new("hallworld")
        w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value = (0.32, 0.22, 0.14, 1)
        w.node_tree.nodes["Background"].inputs[1].default_value = 0.55
        bpy.context.scene.world = w
        L.treasure_hall(rng)
        info["light"] = [("key", 2.0, (math.radians(62), 0, math.radians(18)), True), ("fill", 1.5, (math.radians(75), 0, math.radians(200)), False)]
    else:
        L.sky(top=(0.1, 0.12, 0.3), horizon=(0.3, 0.3, 0.5))
        L.meadow(rng, grass=(0.1, 0.2, 0.15))
        info["light"] = [("key", 1.6, (math.radians(55), 0, math.radians(30)), True)]
    for tag in info["light"]:
        nm, en, rot, shadow = tag
        ld = bpy.data.lights.new(nm, "SUN")
        ld.energy, ld.angle, ld.use_shadow = en, math.radians(1.2), shadow
        o = bpy.data.objects.new(nm, ld)
        o.rotation_euler = rot
        bpy.context.scene.collection.objects.link(o)
    return [o for o in bpy.data.objects if o not in before], info


def clear_objects(objs):
    for o in objs:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
        except Exception:  # noqa: BLE001
            pass


# ===================================================================== camera
SIZE_DIST = {"wide": 5.8, "medium": 3.4, "close": 2.1, "extreme": 1.4}


def smooth(t):
    return t * t * (3 - 2 * t)


def animate_camera(cam, target, beat, n_frames, subj_fn, subj_h, face_yaw, rng, hall=False):
    """Keyframe camera + look-at target for the beat; the camera follows the subject."""
    mv = beat["camera"]["move"]
    d0 = SIZE_DIST.get(beat["camera"]["from"], 4.2) * (0.8 if hall else 1.0)
    d1 = SIZE_DIST.get(beat["camera"]["to"], 4.2) * (0.8 if hall else 1.0)
    az0 = az1 = math.radians(28)       # azimuth relative to the subject's front (0 = straight on)
    el0 = el1 = math.radians(6)
    if mv == "orbit":
        az0, az1 = math.radians(-35), math.radians(45)
    elif mv == "crane_up":
        el0, el1 = math.radians(-3), math.radians(32)
    elif mv == "pull_out":
        d0, d1 = min(d0, d1), max(d0, d1)
    elif mv == "push_in":
        d0, d1 = max(d0, d1), min(d0, d1)
    shake = 0.035 if mv == "handheld_follow" else 0.0
    ph = [rng.uniform(0, 6.28) for _ in range(6)]
    for f in range(n_frames):
        sx, sy, sz = subj_fn(f)
        t = smooth(f / max(n_frames - 1, 1))
        d = d0 + (d1 - d0) * t
        az = az0 + (az1 - az0) * t
        el = el0 + (el1 - el0) * t
        yaw = face_yaw + az  # camera sits in front of the subject
        tgt = Vector((sx, sy, sz + subj_h * (0.55 if d > 3 else 0.72)))
        pos = tgt + Vector((math.cos(yaw) * d * math.cos(el), math.sin(yaw) * d * math.cos(el), d * math.sin(el)))
        if shake:
            tt = f / FPS_ANIM
            pos += Vector((math.sin(tt * 7 + ph[0]) * shake, math.sin(tt * 5.3 + ph[1]) * shake, math.sin(tt * 9 + ph[2]) * shake * 0.7))
            tgt += Vector((math.sin(tt * 6 + ph[3]) * shake * 0.6, math.sin(tt * 4.4 + ph[4]) * shake * 0.6, 0))
        cam.location = pos
        cam.keyframe_insert("location", frame=f + 1)
        target.location = tgt
        target.keyframe_insert("location", frame=f + 1)


# ===================================================================== cast planning
def make_cast(shots):
    text = " ".join(b["text"] for b in shots["beats"]).lower()
    female = bool(re.search(r"\b(she|her|girl|woman|queen|princess|lady|witch)\b", text)) and not re.search(r"\b(he|his|him|shepherd|man|boy|king)\b", text)
    hero = {"id": "hero", "kind": "female" if female else "male", "hair": "Hair_Long" if female else "Hair_SimpleParted",
            "beard": not female, "cloth": (0.46, 0.33, 0.2) if "shepherd" in text else (0.25, 0.3, 0.5), "scale": 1.0}
    other = None
    m = re.search(r"\b(little man|dwarf|stranger|old man|gnome|wizard|king|witch|woman|girl|boy|man)\b", text)
    if re.search(r"\b(little man|dwarf|gnome)\b", text):
        other = {"id": "other", "kind": "male", "hair": "Hair_Buzzed", "beard": True, "cloth": (0.15, 0.4, 0.25), "scale": 0.62, "label": "little man"}
    elif m and m.group(1) not in ("man", "boy"):
        other = {"id": "other", "kind": "female" if m.group(1) in ("witch", "woman", "girl") else "male", "hair": "Hair_Buns",
                 "beard": False, "cloth": (0.5, 0.2, 0.4), "scale": 1.0, "label": m.group(1)}
    return hero, other


def first_beat_with(shots, pattern):
    for i, b in enumerate(shots["beats"]):
        if re.search(pattern, b["text"], re.I):
            return i
    return 10 ** 6


# ===================================================================== main
def configure_render():
    sc = bpy.context.scene
    r = sc.render
    r.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = A.samples
    try:
        sc.cycles.use_denoising = True
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:  # noqa: BLE001
        sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 1
    r.resolution_x, r.resolution_y, r.resolution_percentage = A.w, A.h, 100
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = "Standard"
    r.use_freestyle = True
    r.line_thickness_mode = "ABSOLUTE"
    r.line_thickness = 1.0
    vl = bpy.context.view_layer
    vl.use_freestyle = True
    fs = vl.freestyle_settings
    ls = fs.linesets[0] if len(fs.linesets) else fs.linesets.new("lines")
    if ls.linestyle is None:
        ls.linestyle = bpy.data.linestyles.new("ink")
    ls.select_silhouette = ls.select_border = ls.select_crease = True
    ls.linestyle.color = (0.06, 0.045, 0.04)
    ls.linestyle.thickness = 2.2 * (A.h / 960.0)


def main():
    global SCENE
    shots = json.loads(Path(A.shots).read_text())
    timing = {t["id"]: t for t in json.loads(Path(A.timing).read_text())}
    rng = random.Random(A.seed)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    SCENE = bpy.context.scene
    configure_render()

    # ---- animation library: UAL packs from the vendor dir (+ any extra test files)
    lib = ClipLib()
    for p in sorted((VENDOR / "animations").glob("**/*.glb")):
        if "mannequin" in p.name.lower() and "animation" not in p.name.lower() and not re.search(r"Animation", p.name):
            continue
        try:
            lib.add_file(p)
        except Exception as e:  # noqa: BLE001
            warn(f"clip file {p.name}: {e!r}")
    for p in [x for x in A.lib_extra.split(",") if x]:
        lib.add_file(p)
    LOG["library"] = {"sources": len(lib.sources), "actions": sum(len(a) for _, _, a in lib.sources)}

    # ---- cast
    hero_spec, other_spec = make_cast(shots)
    chars = {}
    custom = [x for x in A.char_glb.split(",") if x]
    for i, spec in enumerate([hero_spec] + ([other_spec] if other_spec else [])):
        try:
            if custom:
                spec["file"] = custom[min(i, len(custom) - 1)]
                spec["attach"] = []
            else:
                kind = "Female" if spec["kind"] == "female" else "Male"
                spec["file"] = str(VENDOR / "characters" / "ubc" / f"Superhero_{kind}_FullBody.fbx")
                spec["attach"] = [str(VENDOR / "characters" / "ubc" / f"{spec['hair']}.fbx")] if spec.get("hair") else []
                if spec.get("beard"):
                    spec["attach"].append(str(VENDOR / "characters" / "ubc" / "Hair_Beard.fbx"))
            chars[spec["id"]] = Character(spec["id"], spec, rng)
        except Exception as e:  # noqa: BLE001
            warn(f"character {spec['id']}: {e!r}\n{traceback.format_exc()[-400:]}")
    if "hero" not in chars:
        raise RuntimeError("could not build the hero character")
    other_from = first_beat_with(shots, r"little man|dwarf|stranger|old man|gnome|wizard|king|witch|woman|girl")

    # ---- camera rig
    cd = bpy.data.cameras.new("cam")
    cd.lens = 32
    cam = bpy.data.objects.new("cam", cd)
    SCENE.collection.objects.link(cam)
    tgt = bpy.data.objects.new("camtarget", None)
    SCENE.collection.objects.link(tgt)
    tc = cam.constraints.new("TRACK_TO")
    tc.target, tc.track_axis, tc.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    SCENE.camera = cam

    beats = shots["beats"]
    only = set(x for x in A.only.split(",") if x)
    total_frames = 0
    for bi, b in enumerate(beats):
        if only and b["id"] not in only:
            continue
        t0 = timing[b["id"]]["start"]
        t1 = timing[beats[bi + 1]["id"]]["start"] if bi + 1 < len(beats) else timing[b["id"]]["end"] + 1.6
        dur = max(t1 - t0, 0.8)
        n24 = int(round(dur * FPS_ANIM))
        nvis = int(round(dur * A.fps))
        first_vis = int(round(t0 * A.fps))
        t_beat = time.time()
        try:
            setname = b["setting"]["name"]
            objs, sinfo = build_set(setname, random.Random(A.seed + bi * 13), b.get("props", []))
            hall = setname in ("treasure hall", "castle", "house interior")
            hero = chars["hero"]
            others = [chars["other"]] if ("other" in chars and bi >= other_from) else []
            cast_now = [hero] + others
            # staging: hero faces the camera diagonal; a second character stands opposite
            loco = [a for a in b["actions"] if a in LOCOMOTION]
            speed = LOCOMOTION[loco[0]] if loco else 0.0
            dist = speed * dur
            base = Vector((0.0, 6.0 if hall else 3.0, 0.0))
            face = math.radians(-60) if not hall else math.radians(-80)   # hero looks toward the lens, a little off-axis
            if loco:
                direction = Vector((math.cos(face), math.sin(face), 0))  # walks forward, toward the camera
                start = base - direction * dist * 0.5
            else:
                direction, start = Vector((0, 0, 0)), base
            info_beat = {"setting": setname, "dur": round(dur, 2), "anim": []}
            for ci, ch in enumerate(cast_now):
                tags = (b["actions"] if ci == 0 else (["talk"] if b.get("has_dialogue") else ["idle"]))
                tag = tags[0] if tags else "idle"
                info_beat["anim"].append({"who": ch.id, **ch.animate(lib, tag, n24)})
                off = Vector((1.3 * ci, -0.4 * ci, 0))
                ch.place(tuple(start + off * (1 if ci else 0)), face if ci == 0 else face + math.radians(150))
                if ci == 0 and loco:
                    ch.root.animation_data_clear()
                    for f in (1, n24):
                        ch.root.location = tuple(start + direction * dist * ((f - 1) / max(n24 - 1, 1)))
                        ch.root.keyframe_insert("location", frame=f)
                    for fc in ch.root.animation_data.action.fcurves:
                        for kp in fc.keyframe_points:
                            kp.interpolation = "LINEAR"
            hh = hero.height * hero.scale

            def subj_fn(f, start=start, direction=direction, dist=dist, n24=n24):
                p = start + direction * dist * (f / max(n24 - 1, 1))
                return (p.x, p.y, 0.0)

            animate_camera(cam, tgt, b, n24, subj_fn, hh, face, random.Random(A.seed + bi), hall)
            SCENE.frame_start, SCENE.frame_end = 1, n24
            for k in range(nvis):
                f = 1 + int(round(k * FPS_ANIM / A.fps))
                SCENE.frame_set(min(f, n24))
                SCENE.render.filepath = str(OUT / f"f_{first_vis + k + 1:05d}.png")
                bpy.ops.render.render(write_still=True)
            total_frames += nvis
            info_beat["frames"] = nvis
            info_beat["seconds"] = round(time.time() - t_beat, 1)
            LOG["beats"][b["id"]] = info_beat
            clear_objects(objs)
            for w in list(bpy.data.worlds):
                if w.users == 0:
                    bpy.data.worlds.remove(w)
        except Exception as e:  # noqa: BLE001
            LOG["beats"][b["id"]] = {"error": repr(e)[:300], "trace": traceback.format_exc()[-700:]}
            print("beat error", b["id"], e, flush=True)
        save_log()
    LOG["total_frames"] = total_frames
    LOG["status"] = "ok"
    save_log()


try:
    main()
except Exception as e:  # noqa: BLE001
    LOG["status"] = "error"
    LOG["error"] = repr(e)[:400]
    LOG["trace"] = traceback.format_exc()[-1200:]
    save_log()
    raise
