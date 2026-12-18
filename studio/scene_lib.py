"""Procedural set dressing for Blender (no external assets needed): every builder returns a Blender object/collection.

All materials are Toon BSDF so props share the characters' cel-shaded look; Freestyle inks the outlines.
Builders take a `rng` (random.Random) so scenes are reproducible from a seed.
"""
import math
import random

import bpy
import bmesh
from mathutils import Vector


# ------------------------------------------------------------------ materials
def toon_mat(name, rgb, size=0.55, smooth=0.05, emission=0.0):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    toon = nt.nodes.new("ShaderNodeBsdfToon")
    toon.inputs["Color"].default_value = (*rgb, 1.0)
    toon.inputs["Size"].default_value = size
    toon.inputs["Smooth"].default_value = smooth
    if emission > 0:
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = (*rgb, 1.0)
        em.inputs["Strength"].default_value = emission
        add = nt.nodes.new("ShaderNodeAddShader")
        nt.links.new(toon.outputs["BSDF"], add.inputs[0])
        nt.links.new(em.outputs["Emission"], add.inputs[1])
        nt.links.new(add.outputs["Shader"], out.inputs["Surface"])
    else:
        nt.links.new(toon.outputs["BSDF"], out.inputs["Surface"])
    return m


def _assign(obj, mat):
    if obj.type == "MESH":
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    return obj


def _link(obj, coll=None):
    (coll or bpy.context.scene.collection).objects.link(obj)
    return obj


def mesh_obj(name, bm, mat, loc=(0, 0, 0), coll=None):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    _assign(o, mat)
    o.location = loc
    return _link(o, coll)


def ico(name, mat, loc, scale=(1, 1, 1), sub=2, coll=None):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=1.0)
    o = mesh_obj(name, bm, mat, loc, coll)
    o.scale = scale
    return o


def cyl(name, mat, loc, r=0.5, h=1.0, seg=12, coll=None, rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=h)
    o = mesh_obj(name, bm, mat, loc, coll)
    o.rotation_euler = rot
    return o


def cone(name, mat, loc, r=0.5, h=1.0, seg=8, coll=None, r2=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r2, depth=h)
    return mesh_obj(name, bm, mat, loc, coll)


def box(name, mat, loc, size=(1, 1, 1), coll=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    o = mesh_obj(name, bm, mat, loc, coll)
    o.scale = size
    return o


# ------------------------------------------------------------------ sky / light
def sky(top=(0.35, 0.58, 0.9), horizon=(0.95, 0.88, 0.75), strength=1.0):
    w = bpy.data.worlds.new("sky")
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    texc = nt.nodes.new("ShaderNodeTexCoord")
    mapr = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(texc.outputs["Window"], sep.inputs[0])
    nt.links.new(sep.outputs["Y"], mapr.inputs["Value"])
    mapr.inputs["From Min"].default_value = 0.3
    mapr.inputs["From Max"].default_value = 1.0
    nt.links.new(mapr.outputs["Result"], ramp.inputs["Fac"])
    ramp.color_ramp.elements[0].color = (*horizon, 1)
    ramp.color_ramp.elements[1].color = (*top, 1)
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    bpy.context.scene.world = w
    return w


def point_light(name, loc, energy=300, color=(1.0, 0.75, 0.45), radius=0.25):
    ld = bpy.data.lights.new(name, "POINT")
    ld.energy = energy
    ld.color = color
    ld.shadow_soft_size = radius
    o = bpy.data.objects.new(name, ld)
    o.location = loc
    return _link(o)


# ------------------------------------------------------------------ outdoors
def meadow(rng, radius=60.0, grass=(0.30, 0.55, 0.22)):
    """Rolling low-poly ground + ring of mountains + scattered rocks."""
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=48, y_segments=48, size=radius)
    for v in bm.verts:
        d = math.hypot(v.co.x, v.co.y)
        v.co.z = (math.sin(v.co.x * 0.11) * math.cos(v.co.y * 0.09) * 0.9 + rng.uniform(-0.05, 0.05)) * min(1.0, d / 14.0) \
            if d > 6 else 0.0
    g = mesh_obj("ground", bm, toon_mat("grass", grass, 0.7, 0.2))
    for i in range(14):  # mountain ring
        a = i / 14 * math.tau + rng.uniform(-0.15, 0.15)
        r = rng.uniform(80, 110)
        h = rng.uniform(14, 28)
        w = rng.uniform(22, 34)
        cone(f"mtn{i}", toon_mat("rock", (0.58, 0.64, 0.78), 0.5, 0.05), (math.cos(a) * r, math.sin(a) * r, h / 2 - 1), w, h, 7)
        cone(f"snow{i}", toon_mat("snow", (0.93, 0.95, 1.0), 0.5, 0.05), (math.cos(a) * r, math.sin(a) * r, h - h * 0.12 - 1), w * 0.2, h * 0.24, 7)
    for i in range(18):
        a, r = rng.uniform(0, math.tau), rng.uniform(5, 30)
        s = rng.uniform(0.3, 1.1)
        ico(f"rock{i}", toon_mat("rock2", (0.52, 0.5, 0.48)), (math.cos(a) * r, math.sin(a) * r, s * 0.3), (s, s * 0.8, s * 0.6), 1)
    return g


def tree(rng, loc, h=3.2):
    cyl("trunk", toon_mat("bark", (0.36, 0.24, 0.14)), (loc[0], loc[1], h * 0.2), 0.18, h * 0.4, 7)
    for k in range(3):
        cone("leaf", toon_mat("pine", (0.12, 0.38, 0.2)), (loc[0], loc[1], h * (0.45 + 0.2 * k)), 1.2 - 0.28 * k, 1.3, 8)


def sheep(rng, loc, rot=0.0, s=1.0):
    wool, face = toon_mat("wool", (0.97, 0.96, 0.92), 0.5, 0.08), toon_mat("sheepface", (0.18, 0.16, 0.15))
    x, y, z = loc
    parts = [ico("body", wool, (x, y, z + 0.55 * s), (0.55 * s, 0.38 * s, 0.38 * s), 2)]
    for dx, dy in ((0.2, 0.12), (0.2, -0.12), (-0.2, 0.12), (-0.2, -0.12)):
        parts.append(ico("puff", wool, (x + dx * s, y + dy * s, z + 0.78 * s), (0.22 * s,) * 3, 1))
    parts.append(ico("head", face, (x + 0.55 * s, y, z + 0.62 * s), (0.17 * s, 0.13 * s, 0.15 * s), 1))
    for dx, dy in ((0.28, 0.14), (0.28, -0.14), (-0.28, 0.14), (-0.28, -0.14)):
        parts.append(cyl("leg", face, (x + dx * s, y + dy * s, z + 0.17 * s), 0.05 * s, 0.34 * s, 6))
    empty = bpy.data.objects.new("sheep", None)
    _link(empty)
    empty.location = (0, 0, 0)
    for p in parts:
        p.parent = empty
    # rotate whole sheep about its own centre
    empty.rotation_euler = (0, 0, rot)
    empty.location = Vector((x, y, 0)) - Vector((x, y, 0))
    return empty


def blue_flower(loc, s=1.0):
    petal, stem, mid = toon_mat("bluepetal", (0.15, 0.35, 1.0), 0.5, 0.05, 0.6), toon_mat("stem", (0.2, 0.55, 0.2)), toon_mat("flowermid", (1.0, 0.85, 0.25))
    x, y, z = loc
    cyl("stem", stem, (x, y, z + 0.18 * s), 0.012 * s, 0.36 * s, 6)
    for k in range(6):
        a = k / 6 * math.tau
        ico("petal", petal, (x + math.cos(a) * 0.045 * s, y + math.sin(a) * 0.045 * s, z + 0.37 * s), (0.04 * s, 0.025 * s, 0.012 * s), 1).rotation_euler = (0, 0, a)
    ico("mid", mid, (x, y, z + 0.375 * s), (0.02 * s,) * 3, 1)


# ------------------------------------------------------------------ treasure hall
def treasure_hall(rng, w=14.0, d=22.0, h=7.0):
    stone, floor = toon_mat("stone", (0.34, 0.3, 0.3), 0.5, 0.05), toon_mat("hallfloor", (0.22, 0.2, 0.2), 0.6, 0.1)
    gold = toon_mat("gold", (1.0, 0.72, 0.12), 0.35, 0.04, 0.25)
    box("floor", floor, (0, d / 2 - 2, -0.1), (w, d, 0.2))
    shell = [box("back", stone, (0, d - 2, h / 2), (w, 0.4, h)), box("left", stone, (-w / 2, d / 2 - 2, h / 2), (0.4, d, h)),
             box("right", stone, (w / 2, d / 2 - 2, h / 2), (0.4, d, h)), box("ceil", stone, (0, d / 2 - 2, h), (w, d, 0.4))]
    for o in shell:
        o.visible_shadow = False  # lets the suns light the interior without noisy point lights
    for i in range(4):
        for sx in (-1, 1):
            cyl("col", stone, (sx * (w / 2 - 1.2), 3 + i * 4.5, h / 2), 0.55, h, 10)
            ico("flame", toon_mat("flame", (1.0, 0.55, 0.12), 0.4, 0.05, 6.0), (sx * (w / 2 - 1.3), 3 + i * 4.5, 3.4), (0.16, 0.16, 0.28), 1)
    for i in range(7):  # coin mounds
        x, y = rng.uniform(-w / 2 + 2, w / 2 - 2), rng.uniform(4, d - 5)
        coin_pile(rng, (x, y, 0), rng.uniform(0.9, 1.8))
    for k in range(60):  # loose gems
        gem(rng, (rng.uniform(-w / 2 + 1, w / 2 - 1), rng.uniform(1, d - 4), 0.08))
    return gold


def coin_pile(rng, loc, s=1.2, n=140):
    gold = toon_mat("gold", (1.0, 0.72, 0.12), 0.35, 0.04, 0.25)
    cone("mound", gold, (loc[0], loc[1], s * 0.35), s * 1.1, s * 0.7, 10, r2=s * 0.15)
    for _ in range(n):
        a, r = rng.uniform(0, math.tau), rng.uniform(0, s * 1.0)
        z = max(0.05, s * 0.7 * (1 - r / (s * 1.1))) + rng.uniform(0, 0.12)
        c = cyl("coin", gold, (loc[0] + math.cos(a) * r, loc[1] + math.sin(a) * r, z), 0.09, 0.025, 10)
        c.rotation_euler = (rng.uniform(0, 1.2), rng.uniform(0, 1.2), rng.uniform(0, 3))


def gem(rng, loc):
    colors = [(0.9, 0.1, 0.2), (0.1, 0.5, 1.0), (0.15, 0.85, 0.4), (0.85, 0.2, 0.9), (1.0, 0.9, 0.2)]
    m = toon_mat("gem%d" % rng.randint(0, 4), rng.choice(colors), 0.4, 0.04, 0.5)
    ico("gem", m, loc, (0.11, 0.11, 0.15), 1)


def door(loc, rot=0.0, open_amt=0.0):
    frame, slab = toon_mat("doorframe", (0.25, 0.17, 0.1)), toon_mat("doorslab", (0.4, 0.26, 0.14))
    x, y, z = loc
    box("df1", frame, (x - 1.05, y, 1.4), (0.2, 0.3, 2.9))
    box("df2", frame, (x + 1.05, y, 1.4), (0.2, 0.3, 2.9))
    box("df3", frame, (x, y, 2.9), (2.3, 0.3, 0.2))
    pivot = bpy.data.objects.new("doorpivot", None)
    _link(pivot)
    pivot.location = (x - 0.95, y, 0)
    pivot.rotation_euler = (0, 0, rot)
    s = box("slab", slab, (x + 0.0, y, 1.4), (1.9, 0.12, 2.7))
    s.parent = pivot
    s.matrix_parent_inverse = pivot.matrix_world.inverted()
    return pivot
