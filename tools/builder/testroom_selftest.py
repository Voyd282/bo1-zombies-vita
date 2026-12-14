"""testroom_selftest.py - build_testroom.py on a made-up map zone, no game data:

    python -I tools/builder/testroom_selftest.py

1. writes a small made-up map with zw.py: a floor material (technique set, color map), two lightmap images (one
   R5G6B5), a world with two cells, a floor and a wall, a brush model, a static model's visibility data, dynamic
   prop cells, shadow lists for two lights, a clipmap with two leafs, one box brush with 8 corners (by offset into
   the corner list), the box brush pointer by offset into the brushes, two brush models, and entities with a start
   point;
2. builds the room into it, both vertex layouts (36 and 44 bytes), with the new textures, with --map-textures and
   with --keep-props;
3. reads every new zone back with the repo's zone reader (every stream byte read) and checks the room in it: its
   surfaces, vertices and indices, the new materials and images (each written once, then shared), the cells and
   cull group, the brushes, their corners and the leafs, and that rewriting the new zone gives it back byte for
   byte.
"""
import os
import math
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zw  # noqa: E402
import build_testroom as bt  # noqa: E402
import paths  # noqa: E402

FAILS = []
SPAWN = (100.0, 50.0, 1.0)
PROP = (260.0, 150.0)  # (a model the map leaves standing in the room, like Nacht's mobile generator)


def check(what, ok):
    print("%s %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        FAILS.append(what)


def image(src, name, fmt, w, h, pixels, semantic):
    img = src.alloc(52, 4)
    load = src.alloc(12 + len(pixels), 4)
    src.wr(load + 0, "B", 1)
    src.wr(load + 4, "i", fmt)
    src.wr(load + 8, "i", len(pixels))
    m, o = src.region(load + 12)
    m[o:o + len(pixels)] = pixels
    src.set_ptr(img + 0, load)
    src.wr(img + 4, "B", 3)
    src.wr(img + 5, "B", semantic)
    src.wr(img + 12, "I", len(pixels))
    src.wr(img + 16, "I", len(pixels))
    src.wr(img + 20, "H", w), src.wr(img + 22, "H", h), src.wr(img + 24, "H", 1), src.wr(img + 26, "B", 1)
    src.wr(img + 28, "I", len(pixels))
    src.set_ptr(img + 44, src.cstr(name))
    src.wr(img + 48, "I", bt.r_hash(name))
    return img


def made_up_map(compact):
    src = zw.SrcSpace()
    src.version = zw.ZONE_VERSION | (bt.VERSION_WORLD_COMPACT if compact else 0)
    # the floor material
    ts = src.alloc(528, 4)
    src.set_ptr(ts, src.cstr("gp_fake_techset"))
    col = image(src, "gp_fake_floor_col", 0x31545844, 4, 4, bytes(8), 2)
    mat = src.alloc(192, 4)
    src.set_ptr(mat, src.cstr("gp_fake_floor"))
    src.set_ptr(mat + 176, ts, zw.K_INSERT, "ts")
    nml = image(src, "gp_fake_floor_nml", 0x31545844, 4, 4, bytes(8), 5)
    tex = src.alloc(48, 4)
    src.wr(tex + 7, "B", 2), src.set_ptr(tex + 12, col, zw.K_INSERT, "col")
    src.wr(tex + 16 + 7, "B", 5), src.set_ptr(tex + 16 + 12, col, zw.K_ALIAS, "col")  # (a second map: kept)
    src.wr(tex + 32 + 7, "B", 5), src.set_ptr(tex + 32 + 12, nml)  # (a map written whole with the material)
    src.wr(mat + 170, "B", 3), src.set_ptr(mat + 180, tex)

    ents = (b'{\n"classname" "worldspawn"\n}\n{\n"classname" "script_struct"\n"targetname" "initial_spawn_points"\n'
            b'"origin" "%g %g %g"\n}\n{\n"classname" "info_player_start"\n"origin" "900 900 50"\n}\n'
            b'{\n"origin" "0 0 0"\n"classname" "node_pathnode"\n}\n{\n"origin" "100 0 0"\n"classname" "node_pathnode"\n}\n'
            b'{\n"classname" "script_model"\n"model" "gp_fake_generator"\n"origin" "%g %g 2"\n}\n'
            b'{\n"classname" "actor_zombie_gp_fake"\n"targetname" "start_zone_spawners"\n"script_noteworthy" "zombie_spawner"\n'
            b'"origin" "-900 -50 10"\n"target" "auto91"\n"count" "9999"\n}\n'
            b'{\n"classname" "actor_zombie_gp_fake"\n"targetname" "box_zone_spawners"\n"script_noteworthy" "zombie_spawner"\n'
            b'"origin" "-950 -50 10"\n"target" "auto92"\n}\n'
            b'{\n"classname" "script_struct"\n"targetname" "exterior_goal"\n"target" "gp_win1"\n"origin" "450 1062 18"\n}\n'
            b'{\n"classname" "script_brushmodel"\n"model" "*1"\n"targetname" "gp_win1"\n"script_parameters" "board"\n'
            b'"origin" "474 1016 86"\n}\n'
            b'{\n"classname" "script_struct"\n"targetname" "gp_win1"\n"radius" "36"\n"origin" "450 1014 18"\n}\n'
            b'{\n"classname" "info_volume"\n"model" "*1"\n"targetname" "start_zone"\n"target" "start_zone_spawners"\n'
            b'"script_noteworthy" "player_volume"\n"origin" "9 -154 72"\n}\n'
            b'{\n"classname" "info_volume"\n"model" "*1"\n"targetname" "box_zone"\n"target" "box_zone_spawners"\n'
            b'"script_noteworthy" "player_volume"\n"origin" "64 806 70"\n}\n'
            b'\0' % (SPAWN + PROP))
    me = src.alloc(12, 4)
    src.set_ptr(me, src.cstr("maps/gp_fake.d3dbsp"))
    src.set_ptr(me + 4, src.put(ents, 1))
    src.wr(me + 8, "i", len(ents))

    # the world
    lst = src.alloc(16, 4)
    xassets = src.alloc(8 * 5, 4)
    mat_slot = xassets + 4
    gw = src.alloc(1084, 4)
    src.set_ptr(gw, src.cstr("maps/gp_fake.d3dbsp"))
    stride = 36 if compact else 44
    up, east = bytes([127, 127, 254, 64]), bytes([254, 127, 127, 64])
    quads = [((-1000, -1000, 0), (1000, -1000, 0), (1000, 1000, 0), (-1000, 1000, 0)), up,
             ((-50, 300, 0), (-50, 400, 0), (-50, 400, 100), (-50, 300, 100)), east]
    vb, lb = bytearray(), bytearray()
    for q in range(2):
        for i, p in enumerate(quads[2 * q]):
            uv = struct.pack("<4f", i & 1, i >> 1, 0.25 + 0.5 * (p[0] + 1000) / 2000, 0.25 + 0.5 * (p[1] + 1000) / 2000)
            if compact:
                vb += struct.pack("<3f", *p) + bytes([200, 190, 180, 1]) + uv + quads[2 * q + 1]
            else:
                vb += struct.pack("<3f", *p) + bytes(4) + bytes([200, 190, 180, 1]) + uv + quads[2 * q + 1] + bytes(4)
    src.wr(gw + 500, "I", 8)
    src.set_ptr(gw + 504, src.put(bytes(vb)))
    lb = bytes(range(16))
    src.wr(gw + 512, "I", len(lb)), src.set_ptr(gw + 516, src.put(lb))
    idx = struct.pack("<12H", 0, 1, 2, 0, 2, 3, 0, 1, 2, 0, 2, 3)
    src.wr(gw + 528, "i", 12), src.set_ptr(gw + 532, src.put(idx))
    lm0 = image(src, "lightmap0_primary", 0x31545844, 4, 4, bytes(8), 1)
    lm1 = image(src, "lightmap0_secondary", 23, 4, 4, bytes(32), 1)
    lms = src.alloc(12, 4)
    src.set_ptr(lms, lm0, zw.K_INSERT, "lm0"), src.set_ptr(lms + 4, lm1, zw.K_INSERT, "lm1")
    src.wr(gw + 356, "i", 1), src.set_ptr(gw + 360, lms)
    src.wr(gw + 16, "i", 2)
    src.wr(gw + 252, "I", 1), src.wr(gw + 256, "I", 2)  # (two lights, the sun first)
    sg = src.alloc(24, 4)
    for i in range(2):
        src.wr(sg + 12 * i, "H", 1), src.set_ptr(sg + 12 * i + 4, src.put(struct.pack("<H", 0), 2))
    src.set_ptr(gw + 828, sg)
    for k in range(3):
        src.wr(gw + 600 + 4 * k, "f", -1000.0), src.wr(gw + 612 + 4 * k, "f", 1000.0)
    mm = src.alloc(8, 4)
    src.set_ptr(mm, mat, zw.K_ALIAS, mat_slot), src.wr(mm + 4, "i", 4096)
    src.wr(gw + 628, "i", 1), src.set_ptr(gw + 632, mm)
    bms = src.alloc(120, 4)
    src.wr(bms + 52, "I", 2), src.wr(bms + 60 + 52, "I", 1), src.wr(bms + 60 + 56, "I", 1)
    src.wr(gw + 592, "i", 2), src.set_ptr(gw + 596, bms)
    cells = src.alloc(112, 4)
    for i in range(2):
        tree = src.alloc(40, 4)
        src.wr(tree + 26, "H", 2)
        src.wr(cells + 56 * i + 24, "i", 1), src.set_ptr(cells + 56 * i + 28, tree)
    src.wr(gw + 320, "i", 2), src.set_ptr(gw + 340, cells)
    d = gw + 836
    src.wr(d, "I", 1), src.wr(d + 8, "I", 2), src.wr(d + 16, "I", 2), src.wr(d + 20, "I", 2), src.wr(d + 24, "I", 2)
    src.wr(d + 28, "I", 2), src.wr(d + 32, "I", 2), src.wr(d + 36, "I", 4), src.wr(d + 40, "I", 4)
    src.set_ptr(d + 44, src.alloc(4, 4))  # (a static model's visibility, runtime)
    src.set_ptr(d + 56, src.alloc(4, 4))
    src.set_ptr(d + 80, src.put(struct.pack("<2H", 0, 1), 2))
    surfs = src.alloc(160, 4)
    for i in range(2):
        a = surfs + 80 * i
        src.wr(a + 28, "i", 4 * i), src.wr(a + 32, "H", 4), src.wr(a + 34, "H", 2), src.wr(a + 36, "i", 6 * i)
        src.wr(a + 40, "f", 1600.0), src.wr(a + 44, "i", -1), src.wr(a + 55, "B", 1), src.wr(a + 53, "B", 1)
        src.set_ptr(a + 48, mat, zw.K_ALIAS, mat_slot)
    src.set_ptr(d + 88, surfs)
    src.wr(gw + 948, "I", 1), src.wr(gw + 956, "I", 32)
    src.set_ptr(gw + 964, src.alloc(8, 4))
    src.set_ptr(gw + 824, src.alloc(32, 4))

    # collision
    cm = src.alloc(332, 4)
    src.set_ptr(cm, src.cstr("maps/gp_fake.d3dbsp"))
    src.wr(cm + 16, "I", 1)
    corners = b"".join(struct.pack("<3f", (-1000, 1000)[k & 1], (-1000, 1000)[(k >> 1) & 1], (-16, 0)[k >> 2])
                       for k in range(8))
    bv = src.put(corners)
    src.wr(cm + 88, "I", 8), src.set_ptr(cm + 92, bv)
    br = src.alloc(96, 4)
    src.wr(br, "f", -1000.0), src.wr(br + 4, "f", -1000.0), src.wr(br + 8, "f", -16.0), src.wr(br + 12, "i", 0x10001)
    src.wr(br + 16, "f", 1000.0), src.wr(br + 20, "f", 1000.0), src.wr(br + 24, "f", 0.0)
    for k in range(6):
        src.wr(br + 36 + 4 * k, "i", 1)
    src.wr(br + 84, "I", 8), src.set_ptr(br + 88, bv, zw.K_OFFSET)
    src.wr(cm + 148, "H", 1), src.set_ptr(cm + 152, br)
    src.set_ptr(cm + 176, br, zw.K_OFFSET)  # (the box brush: the first brush, by offset)
    src.wr(cm + 64, "I", 1), src.set_ptr(cm + 68, src.put(struct.pack("<H", 0), 2))
    nodes = src.alloc(40, 4)
    src.wr(nodes + 2, "h", 1), src.wr(nodes + 4, "i", 0x10001), src.set_ptr(nodes + 8, src.put(struct.pack("<H", 0), 2))
    src.wr(cm + 56, "I", 2), src.set_ptr(cm + 60, nodes)
    leafs = src.alloc(88, 4)
    for i in range(2):
        src.wr(leafs + 44 * i + 4, "i", 0x10001), src.wr(leafs + 44 * i + 40, "i", i)
    src.wr(cm + 48, "I", 2), src.set_ptr(cm + 52, leafs)
    cms = src.alloc(144, 4)
    src.wr(cms + 28 + 36, "i", 0), src.wr(cms + 72 + 28 + 4, "i", 0x10001), src.wr(cms + 72 + 28 + 36, "i", 1)
    src.wr(cm + 140, "I", 2), src.set_ptr(cm + 144, cms)
    src.set_ptr(cm + 172, me, zw.K_ALIAS, xassets + 8 + 4)

    # the AI's path data: two nodes, linked
    gws = src.alloc(44, 4)
    src.set_ptr(gws, src.cstr("maps/gp_fake.d3dbsp"))
    pd = gws + 4
    pn = src.alloc(128 * 130, 4)
    for i in range(2):
        a = pn + 128 * i
        src.wr(a, "h", 1), src.wr(a + 20, "f", 100.0 * i), src.wr(a + 36, "f", 1.0)
        src.wr(a + 52, "i", -1), src.wr(a + 60, "h", -1), src.wr(a + 62, "H", 1)
        src.set_ptr(a + 64, src.put(struct.pack("<fH6x", 100.0, 1 - i), 4))
    src.wr(pd, "i", 2), src.set_ptr(pd + 4, pn), src.set_ptr(pd + 8, src.alloc(16 * 130, 4))
    src.set_ptr(pd + 16, src.put(struct.pack("<2H", 0, 1), 2))
    src.set_ptr(pd + 20, src.put(struct.pack("<2H", 0, 1), 2))
    src.wr(pd + 24, "i", 1), src.set_ptr(pd + 28, src.put(b"\x03", 1))
    tr = src.alloc(16, 4)
    src.wr(tr, "i", -1), src.wr(tr + 8, "i", 2), src.set_ptr(tr + 12, src.put(struct.pack("<2H", 0, 1), 2))
    src.wr(pd + 32, "i", 1), src.set_ptr(pd + 36, tr)

    for i, (t, h) in enumerate([(zw.ASSET_MATERIAL, mat), (zw.ASSET_MAPENTS, me), (zw.ASSET_CLIPMAP, cm),
                                (zw.ASSET_GAMEWORLD_SP, gws), (zw.ASSET_GFXWORLD, gw)]):

        src.wr(xassets + 8 * i, "i", t)
        src.set_ptr(xassets + 8 * i + 4, h)
    src.wr(lst + 8, "i", 5), src.set_ptr(lst + 12, xassets)
    report = {}
    data = zw.write_zone(src, lst, report=report)
    return data, report


def find(z, assets, t):
    return next(h for tt, h in assets if tt == t)


def test(compact, **opts):
    label = "%d-byte vertices%s" % (36 if compact else 44, "".join(", --" + k.replace("_", "-") for k in opts))
    print("\n== %s" % label)
    data, report = made_up_map(compact)
    zw.read_zone(data, "fake.ff")
    check("the made-up map reads back (pointers %s)" % {k: v for k, v in report.items() if isinstance(v, int)}, True)
    lines = []
    new = bt.build(data, "fake.ff", rep=lambda s="": lines.append(s), **opts)
    print("  " + "\n  ".join(lines))
    z, assets, strings = zw.read_zone(new, "built.ff")  # (raises unless every stream byte is read)
    check("the new zone reads back, every stream byte", True)
    gw, cm = find(z, assets, zw.ASSET_GFXWORLD), find(z, assets, zw.ASSET_CLIPMAP)
    src = zw.SrcSpace(z, strings)
    S = src.rd(gw + 16, "i")
    check("15 surfaces (floor, ceiling, 4 walls, a crate's 5 faces, a pillar's 4)", S == 15)
    stride = 36 if compact else 44
    verts = src.read(src.ptr(gw + 504), 60 * stride)
    pts = [struct.unpack_from("<3f", verts, i * stride) for i in range(60)]
    (x0, y0, z0), (x1, y1, z1) = [tuple(f(p[k] for p in pts) for k in range(3)) for f in (min, max)]
    check("room around the start point: x %g..%g y %g..%g z %g..%g" % (x0, x1, y0, y1, z0, z1),
          x0 < SPAWN[0] < x1 and y0 < SPAWN[1] < y1 and z0 == SPAWN[2] - 2 and z1 - z0 >= 256)
    first = struct.unpack_from("<4f", verts, 16 if compact else 20)
    check("lightmap coordinate from the floor under the start", abs(first[2] - (0.25 + 0.5 * 1100 / 2000)) < 0.01
          and abs(first[3] - (0.25 + 0.5 * 1050 / 2000)) < 0.01)
    cols = {verts[i * stride + (12 if compact else 16):i * stride + (16 if compact else 20)] for i in range(60)}
    check("vertex color: the map's tint, fully opaque (the map's own alpha was 1)", cols == {bytes([200, 190, 180, 255])})
    floor_n = verts[(32 if compact else 36):(36 if compact else 40)]
    check("floor normal taken from the map's own up normal", floor_n == bytes([127, 127, 254, 64]))
    ind = struct.unpack("<%dH" % (6 * S), src.read(src.ptr(gw + 532), 12 * S))
    check("indices: two triangles a quad, the map's winding", ind[:6] == (0, 1, 2, 0, 2, 3))
    # triangle facing: the floor's first triangle must face up (+z)
    a, b, c = pts[0], pts[1], pts[2]
    n = bt.cross(bt.vsub(b, a), bt.vsub(c, a))
    check("the floor faces up", n[2] > 0)
    surfs = src.ptr(gw + 924)
    mats = [src.ptr(surfs + 80 * i + 48) for i in range(S)]
    names = [src.string(src.ptr(m)).decode()[:-1] for m in mats]
    if opts.get("map_textures"):
        check("every face on the map's floor material", set(names) == {"gp_fake_floor"})
    else:
        check("materials %s" % sorted(set(names)), set(names) == {"gp_testroom_floor", "gp_testroom_wall",
                                                                "gp_testroom_ceiling", "gp_testroom_crate"})
        check("each material written once (shared by the surfaces)", len(set(mats)) == 4)
        m = mats[0]
        tex = src.ptr(m + 180)
        img = src.ptr(tex + 12)
        ld = src.ptr(img)
        check("floor color map: our 128x128 R5G6B5 image, pixels in the zone",
              src.string(src.ptr(img + 44)) == b"gp_testroom_floor\0" and src.rd(img + 20, "H") == 128 and
              src.rd(ld + 4, "i") == 23 and src.rd(ld + 8, "i") == 128 * 128 * 2 and
              src.read(ld + 12, 64) == bt.r5g6b5(bt.make_texture("floor"))[:64])
        check("the material's other map is still the map's own", src.ptr(tex + 16 + 12) == src.ptr(
            src.ptr(find(z, assets, zw.ASSET_MATERIAL) + 180) + 12))
        check("the map written whole with the material is shared, not written again",
              src.ptr(tex + 32 + 12) == src.ptr(src.ptr(find(z, assets, zw.ASSET_MATERIAL) + 180) + 32 + 12))
        check("the technique set is shared with the map's material",
              src.ptr(m + 176) == src.ptr(find(z, assets, zw.ASSET_MATERIAL) + 176))
        check("the material list holds the 4 new materials", src.rd(gw + 628, "i") == 5)
    cells = src.ptr(gw + 340)
    for i in range(2):
        tree = src.ptr(cells + 56 * i + 28)
        check("cell %d: one tree with all 15 surfaces, cull group 0" % i, src.rd(cells + 56 * i + 24, "i") == 1 and
              src.rd(tree + 26, "H") == 15 and src.rd(cells + 56 * i + 40, "i") == 1 and
              src.rd(src.ptr(cells + 56 * i + 44), "i") == 0)
    grp = src.ptr(gw + 928)
    check("one cull group of 15 surfaces", src.rd(gw + 260, "i") == 1 and src.rd(grp + 24, "i") == 15)
    check("static surfaces 15, sorted list 0..14", src.rd(gw + 844, "I") == 15 and struct.unpack(
        "<15H", src.read(src.ptr(gw + 916), 30)) == tuple(range(15)))
    bm = src.ptr(gw + 596)
    check("brush model 0 is the room, 1 draws nothing", src.rd(bm + 52, "I") == 15 and src.rd(bm + 112, "I") == 0)
    sg = src.ptr(gw + 828)
    check("shadow lists emptied", all(src.rd(sg + 12 * i, "H") == 0 and not src.ptr(sg + 12 * i + 4)
                                      for i in range(2)))
    if opts.get("keep_props"):
        check("static model kept", src.rd(gw + 836, "I") == 1 and src.ptr(gw + 880) and src.rd(cm + 16, "I") == 1)
    else:
        check("static models and props left out", src.rd(gw + 836, "I") == 0 and not src.ptr(gw + 880) and
              not src.ptr(gw + 964) and not src.ptr(gw + 824) and src.rd(cm + 16, "I") == 0)
    nb = src.rd(cm + 148, "H")
    br = src.ptr(cm + 152)
    check("brushes: the map's 1 and the room's 8", nb == 9)
    bv = src.ptr(cm + 92)
    check("brush corners: 8 + 64", src.rd(cm + 88, "I") == 72)
    ok = src.ptr(br + 88) == bv
    for i in range(1, 9):
        b = br + 96 * i
        cv = src.ptr(b + 88)
        cs = [struct.unpack_from("<3f", src.read(cv + 12 * k, 12)) for k in range(8)]
        mn, mx = tuple(src.rd(b + 4 * k, "f") for k in range(3)), tuple(src.rd(b + 16 + 4 * k, "f") for k in range(3))
        ok = ok and src.rd(b + 12, "i") == 0x10001 and src.rd(b + 84, "I") == 8 and cv == bv + 96 * i and \
            all(min(c[k] for c in cs) == mn[k] and max(c[k] for c in cs) == mx[k] for k in range(3)) and \
            src.rd(b + 36, "i") == 1
    check("each room brush: solid like the map's, its 8 corners right, the map's brush still at the list start", ok)
    check("the box brush still points at the first brush", src.ptr(cm + 176) == br)
    nodes = src.ptr(cm + 60)
    check("a third brush node with brushes 1..8",
          src.rd(cm + 56, "I") == 3 and src.rd(nodes + 40 + 2, "h") == 8 and
          struct.unpack("<8H", src.read(src.ptr(nodes + 48), 16)) == tuple(range(1, 9)))
    leafs, cms = src.ptr(cm + 52), src.ptr(cm + 144)
    check("both leafs use it", all(src.rd(leafs + 44 * i + 36, "i") == 2 and src.rd(leafs + 44 * i + 4, "i") == 0x10001
                                   for i in range(2)))
    check("world model uses it, brush model 1 collides no more", src.rd(cms + 28 + 36, "i") == 2 and
          src.rd(cms + 72 + 28 + 4, "i") == 0 and src.rd(cms + 72 + 28 + 36, "i") == 0)
    (rmin, rmax), boxes = bt.plan_room([SPAWN])
    check_paths(z, assets, src, boxes, rmin, rmax)
    again = zw.write_zone(src, zw.LIST, strings)
    check("rewriting the new zone gives it back byte for byte", zw.zone_stream(again) == zw.zone_stream(new))


def check_paths(z, assets, src, boxes, rmin, rmax, rooms=None):
    gws = find(z, assets, zw.ASSET_GAMEWORLD_SP)
    nodes, links, vis, recs = paths.read(src, gws)
    me = find(z, assets, zw.ASSET_MAPENTS)
    ents = bt.parse_entities(src.string(src.ptr(me + 4)).decode("latin-1"))
    props = paths.prop_obstacles(ents, (rmin, rmax))
    check("the map's model in the rooms is found and kept clear of", len(props) == 1)
    want, _, _ = paths.plan_nodes((rmin, rmax), boxes + props, SPAWN)
    n = len(nodes)
    check("zombie paths: %d nodes over the floor (the map's 2 replaced), as planned" % n,
          n == len(want) and all(abs(a[k] - b[k]) < 1e-3 for a, b in zip(nodes, want) for k in range(3)))
    check("every node on the floor", all(p[2] == rmin[2] for p in nodes))
    check("node 0 is near the start", math.hypot(nodes[0][0] - SPAWN[0], nodes[0][1] - SPAWN[1]) < 100)
    walk = paths._blocking(boxes + props, rmin[2], paths.STEP_UP, paths.BODY)
    check("no node inside or against a solid box", all(paths.clear(p[:2], p[:2], walk, paths.CLEAR - 1) for p in nodes))
    pairs = {(i, j) for i in links for j, _ in links[i]}
    check("%d links, both ways, in node order, distances right" % len(pairs),
          all((j, i) in pairs for i, j in pairs) and
          all([j for j, _ in links[i]] == sorted(j for j, _ in links[i]) for i in links) and
          all(abs(d - math.hypot(nodes[j][0] - nodes[i][0], nodes[j][1] - nodes[i][1])) < 1e-2
              for i in links for j, d in links[i]))
    check("every link a straight walk, clear of every box by %g" % paths.CLEAR,
          all(paths.clear(nodes[i][:2], nodes[j][:2], walk, paths.CLEAR - 1e-3) for i, j in pairs))
    check("every node reachable from node 0", len(paths.reachable(links)) == n)
    check("visibility: %d bytes, a full square of bits" % len(vis), len(vis) == (n * n + 7) // 8)
    check("visibility: every node sees itself", all(paths.vis_of(vis, n, i, i) for i in range(n)))
    check("visibility: both ways, and every linked pair sees each other",
          all(paths.vis_of(vis, n, i, j) == paths.vis_of(vis, n, j, i) for i in range(n) for j in range(n) if i != j)
          and all(paths.vis_of(vis, n, i, j) for i, j in pairs))
    leaves = [r[2] for r in recs if r[0] < 0]
    check("lookup tree: %d records, each node in one leaf, and the walk to each node's point finds it" % len(recs),
          sorted(i for lf in leaves for i in lf) == list(range(n)) and
          all(i in paths.find_tree(recs, nodes, nodes[i]) for i in range(n)) and recs[0][0] >= 0)
    text = src.string(src.ptr(me + 4)).decode("latin-1")
    check("nothing within %g of the map's model" % paths.PROP_RADIUS, all(
        max(abs(p[0] - PROP[0]), abs(p[1] - PROP[1])) > paths.PROP_RADIUS for p in nodes))
    check("entity string: %d node entities in node order, the other entities kept" % n,
          text.count('"node_pathnode"') == n and "initial_spawn_points" in text and "info_player_start" in text and
          '"origin" "%g %g %g"' % nodes[-1] in text and src.rd(me + 8, "i") == len(text))
    if rooms:
        cols, rows = rooms
        per = [sum(rmin[0] + i * bt.ROOM_SIZE < p[0] < rmin[0] + (i + 1) * bt.ROOM_SIZE and
                   rmin[1] + j * bt.ROOM_SIZE < p[1] < rmin[1] + (j + 1) * bt.ROOM_SIZE for p in nodes)
               for i in range(cols) for j in range(rows)]
        check("nodes in every room: %s" % per, all(c >= 8 for c in per))
        doors = [b for b in boxes if b[0].endswith(" lintel")]
        ok = True
        for b in doors:
            c = ((b[1][0] + b[2][0]) / 2, (b[1][1] + b[2][1]) / 2)
            k = next((k for k, p in enumerate(nodes) if abs(p[0] - c[0]) < 1e-3 and abs(p[1] - c[1]) < 1e-3), None)
            axis = 0 if b[2][0] - b[1][0] < b[2][1] - b[1][1] else 1  # (the wall's thin side)
            sides = {nodes[j][axis] > c[axis] for j, _ in links[k]} if k is not None else set()
            ok = ok and sides == {True, False}
        check("a node in each of the %d doorways, linked into both rooms" % len(doors), ok)


def walkable(boxes, rmin, rmax, start, radius=15.0, step=16.0):
    """the room centres a player (radius 15, standing 72 high) can reach from start, walking on the floor"""
    z0, z1 = rmin[2] + 1, rmin[2] + 72

    def free(x, y):
        for _, mn, mx, _, _ in boxes:
            if mx[2] <= z0 or mn[2] >= z1:
                continue
            if mn[0] - radius < x < mx[0] + radius and mn[1] - radius < y < mx[1] + radius:
                return False
        return True
    nx, ny = int((rmax[0] - rmin[0]) / step), int((rmax[1] - rmin[1]) / step)
    cell = lambda i, j: (rmin[0] + (i + 0.5) * step, rmin[1] + (j + 0.5) * step)
    si, sj = int((start[0] - rmin[0]) / step), int((start[1] - rmin[1]) / step)
    seen, todo = {(si, sj)}, [(si, sj)]
    if not free(*cell(si, sj)):
        return seen, False
    while todo:
        i, j = todo.pop()
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            k = (i + di, j + dj)
            if 0 <= k[0] < nx and 0 <= k[1] < ny and k not in seen and free(*cell(*k)):
                seen.add(k)
                todo.append(k)
    return seen, True


def check_zombies(z, assets, src, rmin, rmax, grid):
    """--zombies: spawners and entrances on path nodes away from the start, windows gone, zone volumes in place"""
    me = find(z, assets, zw.ASSET_MAPENTS)
    ents = bt.parse_entities(src.string(src.ptr(me + 4)).decode("latin-1"))
    gws = find(z, assets, zw.ASSET_GAMEWORLD_SP)
    nodes, _, _, _ = paths.read(src, gws)
    spots = {(round(n[0], 1), round(n[1], 1)) for n in nodes}

    def xyz(e):
        return tuple(float(v) for v in e["origin"].split())

    def in_start(p):
        return rmin[0] <= p[0] <= rmin[0] + bt.ROOM_SIZE and rmin[1] <= p[1] <= rmin[1] + bt.ROOM_SIZE
    sp = [e for e in ents if e.get("classname", "").startswith("actor_zombie")]
    go = [e for e in ents if e.get("targetname") == "exterior_goal"]
    vol = [e for e in ents if e.get("classname") == "info_volume"]
    check("zombies: both spawners kept, on path nodes, no target", len(sp) == 2 and all(
        (round(xyz(e)[0], 1), round(xyz(e)[1], 1)) in spots and "target" not in e for e in sp))
    check("zombies: spawners keep their zone name and count", sorted(e["targetname"] for e in sp) == [
        "box_zone_spawners", "start_zone_spawners"] and any(e.get("count") == "9999" for e in sp))
    if grid:
        check("zombies: spawners and entrances outside the start room", not any(in_start(xyz(e)) for e in sp + go))
    check("zombies: the entrance is open (no boards), on a path node", len(go) == 1 and "target" not in go[0] and
          go[0].get("script_noteworthy") == "no_blocker" and (round(xyz(go[0])[0], 1), round(xyz(go[0])[1], 1)) in spots)
    check("zombies: the window's boards and attack spot are gone", not any(e.get("targetname") == "gp_win1" for e in ents))
    st = [e for e in vol if e.get("targetname") == "start_zone"]
    check("zombies: the start zone's volume is at the start point, its spawner link kept",
          len(st) == 1 and abs(xyz(st[0])[0] - SPAWN[0]) < 1 and abs(xyz(st[0])[1] - SPAWN[1]) < 1 and
          st[0].get("target") == "start_zone_spawners")
    bx = [e for e in vol if e.get("targetname") == "box_zone"]
    check("zombies: the other zone's volume is inside the rooms%s" % (", outside the start room" if grid else ""),
          len(bx) == 1 and rmin[0] < xyz(bx[0])[0] < rmax[0] and rmin[1] < xyz(bx[0])[1] < rmax[1] and
          (not grid or not in_start(xyz(bx[0]))))
    check("zombies: the other entities are kept", any(e.get("classname") == "script_model" for e in ents) and
          any(e.get("classname") == "info_player_start" for e in ents))


def test_rooms(compact, cols, rows):
    print("\n== %d-byte vertices, --rooms %dx%d" % (36 if compact else 44, cols, rows))
    data, _ = made_up_map(compact)
    lines = []
    new = bt.build(data, "fake.ff", rep=lambda s="": lines.append(s), rooms=(cols, rows), zombies=True)
    print("  " + "\n  ".join(lines))
    z, assets, strings = zw.read_zone(new, "built.ff")
    check("the new zone reads back, every stream byte", True)
    gw, cm = find(z, assets, zw.ASSET_GFXWORLD), find(z, assets, zw.ASSET_CLIPMAP)
    src = zw.SrcSpace(z, strings)
    (rmin, rmax), boxes = bt.plan_rooms([SPAWN], cols, rows)
    faces = sum(len(b[4]) for b in boxes)
    S = src.rd(gw + 16, "i")
    check("%d surfaces, one for each face that can be seen" % faces, S == faces)
    check("brushes: the map's 1 and the %d boxes" % len(boxes), src.rd(cm + 148, "H") == 1 + len(boxes))
    nodes = src.ptr(cm + 60)
    check("the new brush node holds every box", src.rd(nodes + 40 + 2, "h") == len(boxes))
    check("the start point is in the first room", rmin[0] < SPAWN[0] < rmin[0] + bt.ROOM_SIZE and
          rmin[1] < SPAWN[1] < rmin[1] + bt.ROOM_SIZE and rmin[2] == SPAWN[2] - 2)
    check("doorways %g high: a player (72) fits" % bt.DOOR_HEIGHT, bt.DOOR_HEIGHT >= 72 + 16)
    seen, ok = walkable(boxes, rmin, rmax, SPAWN)
    centres = [(rmin[0] + (i + 0.5) * bt.ROOM_SIZE, rmin[1] + (j + 0.5) * bt.ROOM_SIZE)
               for i in range(cols) for j in range(rows)]
    half = bt.ROOM_SIZE / 2 - 32  # (anywhere inside the room, away from its walls: the middle holds a crate or pillar)
    reach = [sum(abs(rmin[0] + (a + 0.5) * 16 - c[0]) < half and abs(rmin[1] + (b + 0.5) * 16 - c[1]) < half
                 for a, b in seen) > 300 for c in centres]
    check("every room can be walked into from the start, through the doorways (%d of %d)" % (
        sum(reach), len(reach)), ok and all(reach))
    check("no walking out of the rooms", all(rmin[0] < rmin[0] + (a + 0.5) * 16 < rmax[0] for a, _ in seen))
    inner = [b for b in boxes if b[0].startswith("wall x") or b[0].startswith("wall y")]
    lintels = [b for b in inner if b[0].endswith("lintel")]
    links = (cols - 1) * rows + (rows - 1) * cols
    check("%d doorways, each with its lintel" % links, len(lintels) == links)
    stride = 36 if compact else 44
    verts = src.read(src.ptr(gw + 504), 4 * S * stride)
    ind = struct.unpack("<%dH" % (6 * S), src.read(src.ptr(gw + 532), 12 * S))
    surfs = src.ptr(gw + 924)
    faced = True
    for i in range(S):
        first = src.rd(surfs + 80 * i + 28, "i")
        tri = [struct.unpack_from("<3f", verts, (first + ind[6 * i + k]) * stride) for k in range(3)]
        n = bt.cross(bt.vsub(tri[1], tri[0]), bt.vsub(tri[2], tri[0]))
        nl = math.sqrt(bt.dot(n, n))
        packed = verts[(first * stride) + (32 if compact else 36):(first * stride) + (36 if compact else 40)]
        pn = bt.unpack_normal(packed)
        faced = faced and nl > 0 and bt.dot(n, pn) / nl > 0.99
    check("every face's triangles face the way its normal points", faced)
    check_paths(z, assets, src, boxes, rmin, rmax, (cols, rows))
    check_zombies(z, assets, src, rmin, rmax, cols * rows > 1)
    again = zw.write_zone(src, zw.LIST, strings)
    check("rewriting the new zone gives it back byte for byte", zw.zone_stream(again) == zw.zone_stream(new))


def main():
    t = bt.make_texture("wall")
    check("textures: 128x128 texels", len(t) == 128 * 128)
    for compact in (True, False):
        test(compact)
    test(True, map_textures=True)
    test(True, keep_props=True)
    test_rooms(True, 2, 2)
    test_rooms(False, 3, 2)
    test_rooms(True, 1, 3)
    print("\nFAILED: %d" % len(FAILS) if FAILS else "\nall checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
