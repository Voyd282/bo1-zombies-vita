"""syntax_test.py - a tiny test map that checks, in a few minutes, the parts of to_bo1.py that could not be checked
without the Mod Tools: the patch syntax and which way a patch faces, rigid models as world geometry, clip brushes,
the GDT, the textures and the spawn points.

    python syntax_test.py <out dir>

Writes the same folder layout as to_bo1.py, for a map called tz_syntax_test: a 1024 x 1024 floor in a sealed box,
  ramp A (red)    two patches made the default way, rising to the east, on the left of the start
  ramp B (blue)   the same patches turned over (what --flip does), on the right
  a green box     a rigid model placed as misc_model (what --world models does), ahead of the start
  a yellow strip  on the floor, with an invisible clip wall above it (what --clip makes)
Everything in it is drawn here from flat colours and checkers; nothing comes from any game.

What to look for (tell me what you see; the notes file repeats this):
  1. Radiant opens the map without an error. If it reports a line, send me the line.
  2. Compile (BSP, then lights) without errors, then devmap tz_syntax_test in the PC game.
  3. Which ramp shows its colour from above and lets you walk up it: A (red), B (blue), both or neither.
  4. The red/blue checkers should repeat every 128 units (a player is about 72 tall): bigger or smaller tells me the
     texture scale is off.
  5. The green box is visible and solid or not solid (models need collision of their own).
  6. You can't walk past the yellow strip (the clip wall).
"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objmesh  # noqa: E402
import to_bo1  # noqa: E402

NAME = "tz_syntax_test"


def checker(path, a, b, n=128, cell=16):
    yy, xx = np.mgrid[0:n, 0:n]
    on = ((xx // cell) + (yy // cell)) % 2 == 0
    img = np.where(on[..., None], np.array(a, np.uint8), np.array(b, np.uint8))
    Image.fromarray(img.astype(np.uint8)).save(path)


def ramp_mesh(x0, y0, mat):
    """two triangles and a two-triangle quad climbing 96 units over 256 to the east, 128 wide, counter-clockwise from
    above (OBJ order)"""
    m = objmesh.Mesh()
    pts = []
    for (x, z) in ((0, 0), (128, 48), (256, 96)):
        for y in (0, 128):
            pts.append((x0 + x, y0 + y, z))
    m.pos = np.array(pts, float)
    # corners: 0 (0,0) 1 (0,128) 2 (128,0) 3 (128,128) 4 (256,0) 5 (256,128)
    m.tri_v = np.array([[0, 2, 1], [2, 3, 1],      # first half: two triangles that pair into one quad patch
                        [2, 4, 3], [3, 4, 5]], np.int32)  # second half: paired too unless the shape forbids it
    m.uv = m.pos[:, :2] / 128.0
    m.tri_t = m.tri_v.copy()
    m.nrm = np.zeros((0, 3))
    m.tri_n = -np.ones_like(m.tri_v)
    m.tri_m = np.zeros(4, np.int32)
    m.materials = [mat]
    return m


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    tex = os.path.join(out, "texture_assets", NAME)
    for d in (tex, os.path.join(out, "map_source"), os.path.join(out, "source_data"),
              os.path.join(out, "mods", NAME), os.path.join(out, "model_export", NAME)):
        os.makedirs(d, exist_ok=True)
    colours = {"tz_test_floor": ((140, 140, 140), (120, 120, 120)), "tz_test_a": ((220, 60, 60), (150, 30, 30)),
               "tz_test_b": ((60, 90, 220), (30, 50, 150)), "tz_test_model": ((60, 200, 80), (30, 130, 50)),
               "tz_test_strip": ((240, 210, 40), (200, 170, 20))}
    mats = []
    for name, (a, b) in colours.items():
        p = os.path.join(tex, name + "_c.tga")
        checker(p, a, b)
        mats.append({"name": name, "tga": p, "surface": "concrete", "alpha_test": False})
    world = []
    # floor: one brush, its top in the floor material, the rest caulk
    world += to_bo1.box_brush((-512, -512, -16), (512, 512, 0), to_bo1.CAULK, "tz_test_floor", "top")
    # ramps A (default) and B (turned over)
    for mat, y0, flip in (("tz_test_a", 96, False), ("tz_test_b", -224, True)):
        m = ramp_mesh(-64, y0, mat)
        lines, _, _ = to_bo1.world_patches(m, [{"name": mat}], 1024.0, 16.0, flip)
        world += lines
    # the yellow strip (a thin brush on the floor) and the clip wall above it, across the room at x = 320
    world += to_bo1.box_brush((320, -512, 0), (336, 512, 1), to_bo1.CAULK, "tz_test_strip", "top")
    world += to_bo1.box_brush((320, -512, 1), (336, 512, 256), to_bo1.CLIP)
    # a rigid model: a 64-unit box
    bm = objmesh.Mesh()
    s = 32.0
    corners = np.array([(x, y, z) for z in (0, 64) for y in (-s, s) for x in (-s, s)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris, norms, uvs = [], [], []
    for q in quads:
        for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3])):
            # wound counter-clockwise from outside
            a, b, c = corners[list(t)]
            n = np.cross(b - a, c - a)
            if np.dot(n, (a + b + c) / 3 - np.array([0, 0, 32])) < 0:
                t = (t[0], t[2], t[1])
                n = -n
            n = n / np.linalg.norm(n)
            tris.append(list(t))
            norms.append([n, n, n])
            uvs.append([(corners[k][0] / 64 + corners[k][2] / 64, corners[k][1] / 64) for k in t])
    mpath = os.path.join(out, "model_export", NAME, "tz_test_box.xmodel_export")
    to_bo1.write_xmodel_export(mpath, "tz_test_box", corners, tris, norms, uvs, [0] * len(tris), ["tz_test_model"],
                               {"tz_test_model": "tz_test_model_c.tga"})
    ents = [{"classname": "info_player_start", "origin": "-320 0 8", "angles": "0 0 0"}]
    for k, (dx, dy) in enumerate(((0, 48), (0, -48), (-48, 0), (-48, 48))):
        ents.append({"classname": "script_struct", "targetname": "initial_spawn_points",
                     "origin": "%d %d 8" % (-320 + dx, dy), "angles": "0 0 0"})
    ents.append({"classname": "misc_model", "model": "tz_test_box", "origin": "160 0 0", "angles": "0 0 0"})
    sealed = to_bo1.sealing_box(np.array([-512.0, -512, -16]), np.array([512.0, 512, 256]), 0, to_bo1.CAULK)
    to_bo1.write_map(os.path.join(out, "map_source", NAME + ".map"), world, sealed, ents)
    to_bo1.write_gdt(os.path.join(out, "source_data", NAME + ".gdt"), out, mats, [("tz_test_box", mpath)])
    with open(os.path.join(out, "mods", NAME, "mod.arena"), "w", newline="\r\n") as f:
        f.write('{\n\tmap\t\t"%s"\n\tlongname\t"Syntax test"\n\tgametype\t"zom"\n}\n' % NAME)
    open(os.path.join(out, NAME + "_notes.txt"), "w").write("What to look for" + __doc__.split("What to look for")[1])
    print("written to %s" % out)


if __name__ == "__main__":
    main()
