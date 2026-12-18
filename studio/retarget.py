"""Rig-independent motion retargeting for Blender: drive ANY humanoid armature from joint positions.

Instead of matching rest poses between two skeletons, each limb bone is simply made to AIM along the direction
between two source joints (e.g. upper arm: shoulder -> elbow). Twist stays minimal-arc from the parent chain.
Works the same for Mixamo, Quaternius/UE-mannequin and MakeHuman-style rigs; the source can be CMU BVH
(via studio/bvh.py) or any other joint-position data.

Usage inside Blender:
    import retarget as RT
    roles = RT.detect_roles(armature)               # canonical role -> bone name
    RT.bake(armature, P, name_idx, "clip_name", roles, fps=24)
"""
import re

import bpy
import numpy as np
from mathutils import Matrix

# canonical role -> candidate normalised bone names (prefix/separators stripped, lower-case)
ROLE_CANDIDATES = {
    "hips": ["hips", "pelvis"],
    "spine1": ["spine", "spine1", "spine01"],
    "spine2": ["spine1", "spine2", "spine02", "chest"],
    "spine3": ["spine2", "spine3", "spine03", "upperchest"],
    "neck": ["neck", "neck1", "neck01"],
    "head": ["head"],
    "clav": ["shoulder", "clavicle"],
    "uparm": ["arm", "upperarm"],
    "forearm": ["forearm", "lowerarm"],
    "hand": ["hand"],
    "thigh": ["upleg", "thigh", "upperleg"],
    "shin": ["leg", "calf", "lowerleg", "shin"],
    "foot": ["foot"],
    "toe": ["toebase", "toe", "toes", "ball"],
}


def norm(name):
    n = name.split(":")[-1].lower()
    n = re.sub(r"^(def|mch|org)[_.\-]", "", n)
    return re.sub(r"[\s_.\-]", "", n)


def side_of(name):
    n = name.split(":")[-1].lower()
    if re.search(r"(^|[_.\-\s])(l|left)([_.\-\s]|$)", n) or n.startswith("left") or re.search(r"[_.\-\s]l$", n):
        return "L"
    if re.search(r"(^|[_.\-\s])(r|right)([_.\-\s]|$)", n) or n.startswith("right") or re.search(r"[_.\-\s]r$", n):
        return "R"
    return None


def detect_roles(arm):
    """role (e.g. 'uparm_L') -> actual bone name in this armature."""
    bones = list(arm.data.bones)
    roles, spine = {}, []

    def depth(b):
        d = 0
        while b.parent:
            b, d = b.parent, d + 1
        return d

    for bone in bones:
        b = bone.name
        low = re.sub(r"^(def|mch|org)[_.\-]", "", b.split(":")[-1].lower())
        n = norm(b)
        s_ = side_of(re.sub(r"^(def|mch|org)[_.\-]", "", b.split(":")[-1]))
        base = re.sub(r"^(left|right)", "", n)
        if s_:
            base = re.sub(r"(left|right)$", "", base)
            if re.search(r"[_.\-\s][lr]$", low):
                base = re.sub(r"(?<=[a-z0-9])(l|r)$", "", base)
        if re.match(r"^(spine|chest|upperchest)\d*$", base) and not s_:
            spine.append(bone)
            continue
        for role, cands in ROLE_CANDIDATES.items():
            if role.startswith("spine"):
                continue
            if base in cands:
                key = f"{role}_{s_}" if s_ and role in ("clav", "uparm", "forearm", "hand", "thigh", "shin", "foot", "toe") else role
                if key not in roles:
                    roles[key] = b
    spine.sort(key=lambda x: (depth(x), x.name))
    for i, bone in enumerate(spine[:3]):
        roles[f"spine{i + 1}"] = bone.name
    return roles


def rot_between(a, b):
    a = a / (np.linalg.norm(a) + 1e-12)
    b = b / (np.linalg.norm(b) + 1e-12)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c < -0.999999:  # opposite: any perpendicular axis
        ax = np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0])
        ax /= np.linalg.norm(ax)
        return 2 * np.outer(ax, ax) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


# role -> (source joint from, source joint to) on the CMU skeleton
CMU_AIM = {
    "spine1": ("LowerBack", "Spine"), "spine2": ("Spine", "Spine1"), "spine3": ("Spine1", "Neck"),
    "neck": ("Neck", "Neck1"), "head": ("Neck1", "Head_end"),
    "clav_L": ("LeftShoulder", "LeftArm"), "uparm_L": ("LeftArm", "LeftForeArm"),
    "forearm_L": ("LeftForeArm", "LeftHand"), "hand_L": ("LeftHand", "LeftFingerBase"),
    "clav_R": ("RightShoulder", "RightArm"), "uparm_R": ("RightArm", "RightForeArm"),
    "forearm_R": ("RightForeArm", "RightHand"), "hand_R": ("RightHand", "RightFingerBase"),
    "thigh_L": ("LeftUpLeg", "LeftLeg"), "shin_L": ("LeftLeg", "LeftFoot"),
    "foot_L": ("LeftFoot", "LeftToeBase"), "toe_L": ("LeftToeBase", "LeftToeBase_end"),
    "thigh_R": ("RightUpLeg", "RightLeg"), "shin_R": ("RightLeg", "RightFoot"),
    "foot_R": ("RightFoot", "RightToeBase"), "toe_R": ("RightToeBase", "RightToeBase_end"),
}
AIM_ROLES = list(CMU_AIM)


def dirs_from_bvh(P, name_idx):
    """Direction vectors per role per frame from BVH joint positions (Blender axes)."""
    out = {}
    for role, (a, b) in CMU_AIM.items():
        if a in name_idx and b in name_idx:
            out[role] = P[:, name_idx[b]] - P[:, name_idx[a]]
    hips = P[:, name_idx["Hips"]] - P[0, name_idx["Hips"]]
    return out, hips


def dirs_from_action(src_arm, action, frames, roles_src=None):
    """Evaluate `action` on a source armature and read its bones' world directions (head -> tail) per frame.

    Returns (dirs {role: (F,3)}, hips_delta (F,3) in metres, source_height_m)."""
    scene = bpy.context.scene
    roles_src = roles_src or detect_roles(src_arm)
    if src_arm.animation_data is None:
        src_arm.animation_data_create()
    src_arm.animation_data.action = action
    Rw = np.array(src_arm.matrix_world.to_3x3())
    Tw = np.array(src_arm.matrix_world.translation)
    dirs = {r: [] for r in AIM_ROLES if r in roles_src}
    hips = []
    for f in frames:
        scene.frame_set(int(f), subframe=float(f) - int(f))
        bpy.context.view_layer.update()
        for r in dirs:
            pb = src_arm.pose.bones[roles_src[r]]
            dirs[r].append(Rw @ (np.array(pb.tail) - np.array(pb.head)))
        hb = src_arm.pose.bones[roles_src["hips"]]
        hips.append(Rw @ np.array(hb.head) + Tw)
    hips = np.array(hips)
    heights = [src_arm.matrix_world @ b.head_local for b in src_arm.data.bones]
    zs = [h.z for h in heights]
    h = max(zs) - min(zs)
    return {r: np.array(v) for r, v in dirs.items()}, hips - hips[0], float(h)


def bake(arm, dirs, hips_delta, src_height, clip_name, roles, frame0=1, root="inplace", fps_scale=1.0, action=None):
    """Keyframe `arm` so each role-bone aims along dirs[role][f]. root: 'full' | 'inplace' (keeps vertical bob only)."""
    data = arm.data
    Rw = np.array(arm.matrix_world.to_3x3())
    Rw_inv = np.linalg.inv(Rw)
    rest = {b.name: np.array(b.matrix_local.to_3x3()) for b in data.bones}
    heads = {b.name: np.array(b.head_local) for b in data.bones}
    aim_bone = {roles[r]: r for r in dirs if r in roles}
    order, seen = [], set()

    def visit(b):
        if b.name in seen:
            return
        if b.parent:
            visit(b.parent)
        seen.add(b.name)
        order.append(b)

    for b in data.bones:
        visit(b)
    ztop = heads[roles["head"]][2] if "head" in roles else 1.7
    zfoot = min(heads[roles[k]][2] for k in ("foot_L", "foot_R") if k in roles) if ("foot_L" in roles or "foot_R" in roles) else 0.0
    scale = (ztop - zfoot) / src_height if src_height else 1.0
    hips_b = roles.get("hips")
    if arm.animation_data is None:
        arm.animation_data_create()
    act = action or arm.animation_data.action or bpy.data.actions.new(clip_name)
    arm.animation_data.action = act
    nF = len(next(iter(dirs.values())))
    for f in range(nF):
        final = {}
        for b in order:
            n = b.name
            Rr = rest[n]
            if b.parent:
                pn = b.parent.name
                Pm = final[pn]
                L = rest[pn].T @ Rr
                C = Pm @ L
            else:
                Pm, L, C = np.eye(3), Rr, Rr
            D = C
            if n in aim_bone:
                d = Rw_inv @ dirs[aim_bone[n]][f]
                if np.linalg.norm(d) > 1e-9:
                    D = rot_between(C[:, 1], d) @ C
            Bm = (L.T @ Pm.T @ D) if b.parent else (Rr.T @ D)
            pb = arm.pose.bones[n]
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = Matrix(Bm.tolist()).to_quaternion()
            pb.keyframe_insert("rotation_quaternion", frame=frame0 + f * fps_scale)
            final[n] = D
            if n == hips_b:
                dlt = np.array(hips_delta[f], dtype=float)
                if root == "inplace":
                    dlt = np.array([0.0, 0.0, dlt[2]])
                pb.location = tuple(Rr.T @ (Rw_inv @ (scale * dlt)))
                pb.keyframe_insert("location", frame=frame0 + f * fps_scale)
    return act
