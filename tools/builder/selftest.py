"""selftest.py - the zone writer (zw.py) on made-up structures, no game data:

    python -I tools/builder/selftest.py

1. builds small models that share a material (written once, then by alias) and a bone list (by offset), with a
   technique set and an image, one model with an unnamed bone, two images with their pixels in the zone, and an
   entity string, and writes them into a zone;
2. reads that zone back with the repo's own zone reader (converter/zonereader): every stream byte read, the shared
   parts shared;
3. rewrites the zone with itself as the source and checks that the new stream is the same, byte for byte - the check
   rewrite_zone.py makes on a real converted map.
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zw  # noqa: E402

FAILS = []


def check(what, ok):
    print("%s %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        FAILS.append(what)


def build_image(src, name, pixels=b""):
    """pixels: data kept in the zone (the engine reads it into its temp block), or none (an .iwi outside)"""
    img = src.alloc(52, 4)
    load = src.alloc(12 + len(pixels), 4)
    src.wr(load + 0, "B", 1)  # levelCount
    src.wr(load + 4, "i", 11)  # format: DXT1
    src.wr(load + 8, "i", len(pixels))  # resourceSize
    m, o = src.region(load + 12)
    m[o:o + len(pixels)] = pixels
    src.set_ptr(img + 0, load)
    src.wr(img + 5, "B", 2)  # semantic: color map
    src.wr(img + 12, "I", 4096)
    src.wr(img + 20, "H", 64)
    src.wr(img + 22, "H", 64)
    src.wr(img + 24, "H", 1)
    src.set_ptr(img + 44, src.cstr(name))
    return img


def build_techset(src, name):
    ts = src.alloc(528, 4)
    src.set_ptr(ts + 0, src.cstr(name))
    return ts


def build_material(src, name, techset, image):
    mat = src.alloc(192, 4)
    src.set_ptr(mat + 0, src.cstr(name))
    src.set_ptr(mat + 176, techset, zw.K_INSERT, "techset")
    tex = src.alloc(16, 4)
    src.wr(tex + 0, "I", 0xA0C7E2C3)  # (a name hash)
    src.wr(tex + 7, "B", 2)  # semantic: color map
    src.set_ptr(tex + 12, image, zw.K_INSERT, "image")
    src.wr(mat + 170, "B", 1)
    src.set_ptr(mat + 180, tex)
    return mat


def build_model(src, name, material_ptr, bones=None, bone_name="tag_origin"):
    """a 1-bone model with one triangle; material_ptr: (target, kind, slot); bones: (target) of an earlier bone
    list to share by offset"""
    m = src.alloc(252, 4)
    src.set_ptr(m + 0, src.cstr(name))
    src.wr(m + 4, "B", 1)  # numBones
    src.wr(m + 5, "B", 1)  # numRootBones
    src.wr(m + 6, "B", 1)  # numsurfs
    if bones:
        src.set_ptr(m + 8, bones, zw.K_OFFSET)
    else:
        names = src.alloc(2, 2)
        src.set_script_string(names, bone_name)
        src.set_ptr(m + 8, names)
    src.set_ptr(m + 24, src.put(b"\0", 1))  # partClassification
    mat = src.put(struct.pack("<8f", 0, 0, 0, 1, 0, 0, 0, 2))  # baseMat: identity
    src.set_ptr(m + 28, mat)
    surf = src.alloc(68, 16)
    src.wr(surf + 1, "B", 1)  # vertListCount
    src.wr(surf + 4, "H", 3)
    src.wr(surf + 6, "H", 1)
    src.set_ptr(surf + 12, src.put(struct.pack("<3H", 0, 1, 2)))
    verts = b"".join(struct.pack("<3ff4BI4B4B", x, y, 0, 1.0, 255, 255, 255, 255, 0, 127, 127, 254, 63, 254, 127,
                                 127, 63) for x, y in ((0, 0), (16, 0), (0, 16)))
    src.set_ptr(surf + 32, src.put(verts))
    tree = src.alloc(40, 4)
    src.wr(tree + 24, "I", 1)
    src.set_ptr(tree + 28, src.put(struct.pack("<6HHH", 0, 0, 0, 65535, 65535, 65535, 0, 0x8001)))
    src.wr(tree + 32, "I", 1)
    src.set_ptr(tree + 36, src.put(struct.pack("<H", 0)))
    vl = src.alloc(12, 4)
    src.wr(vl + 2, "H", 3)
    src.wr(vl + 6, "H", 1)
    src.set_ptr(vl + 8, tree)
    src.set_ptr(surf + 40, vl)
    src.set_ptr(m + 32, surf)
    handles = src.alloc(4, 4)
    src.set_ptr(handles, *material_ptr)
    src.set_ptr(m + 36, handles)
    src.wr(m + 40, "f", 1000.0)  # lod 0 distance
    src.wr(m + 44, "H", 1)  # lod 0 surfaces
    src.wr(m + 216, "h", 1)  # numLods
    return m


def main():
    src = zw.SrcSpace()
    image = build_image(src, "gp_test_col")
    techset = build_techset(src, "gp_test_techset")
    material = build_material(src, "gp_test_mat", techset, image)
    m1 = build_model(src, "gp_test_one", (material, zw.K_INSERT, "mat"))
    m2 = build_model(src, "gp_test_two", (material, zw.K_ALIAS, "mat"), bones=src.ptr(m1 + 8))
    ents = b'{\n"classname" "worldspawn"\n}\n{\n"classname" "info_player_start"\n"origin" "0 0 8"\n}\n\0'
    me = src.alloc(12, 4)
    src.set_ptr(me + 0, src.cstr("maps/gp_test_room.d3dbsp"))
    src.set_ptr(me + 4, src.put(ents, 1))
    src.wr(me + 8, "i", len(ents))
    m3 = build_model(src, "gp_test_three", (material, zw.K_ALIAS, "mat"), bone_name=None)  # (no bone name)
    pix_a = bytes(range(64)) * 2
    pix_b = bytes(range(255, 127, -1)) * 3
    img_a = build_image(src, "gp_test_a", pix_a)  # two images whose pixels share the engine's temp block
    img_b = build_image(src, "gp_test_b", pix_b)
    lst = src.asset_list([(zw.ASSET_XMODEL, m1), (zw.ASSET_XMODEL, m2), (zw.ASSET_MAPENTS, me),
                          (zw.ASSET_XMODEL, m3), (zw.ASSET_IMAGE, img_a), (zw.ASSET_IMAGE, img_b)])
    report = {}
    data = zw.write_zone(src, lst, report=report)
    print("written: %d bytes, pointers %s" % (len(data), report))
    check("two pointers by alias, one by offset, three inserted",
          report[zw.K_ALIAS] == 2 and report[zw.K_OFFSET] == 1 and report[zw.K_INSERT] == 3)

    zone, assets, strings = zw.read_zone(data, "selftest.ff")  # (raises unless every stream byte is read)
    check("the zone reader reads every byte", True)
    check("three models, the entities and two images", [t for t, _ in assets] == [
        zw.ASSET_XMODEL, zw.ASSET_XMODEL, zw.ASSET_MAPENTS, zw.ASSET_XMODEL, zw.ASSET_IMAGE, zw.ASSET_IMAGE])
    for (_, ia), pix in zip(assets[4:], (pix_a, pix_b)):
        ld = zone.rd(ia, "I")
        m, o = zone.region(ld + 12)
        check("image %s: its pixels still there after the temp block was reused" % zw.c_string(
            zone, zone.rd(ia + 44, "I")), zone.rd(ld + 8, "i") == len(pix) and bytes(m[o:o + len(pix)]) == pix)
    check("a bone with no name: script string 0", zone.rd(zone.rd(assets[3][1] + 8, "I"), "H") == 0)
    e = assets[2][1]
    m, o = zone.region(zone.rd(e + 4, "I"))
    check("entity string", bytes(m[o:o + len(ents)]) == ents)
    names = [zw.c_string(zone, zone.rd(a, "I")) for _, a in assets[:2]]
    check("model names %s" % names, names == ["gp_test_one", "gp_test_two"])
    a1, a2 = assets[0][1], assets[1][1]
    h1, h2 = zone.rd(a1 + 36, "I"), zone.rd(a2 + 36, "I")
    check("the material is shared", zone.rd(h1, "I") == zone.rd(h2, "I") != 0)
    check("the bone list is shared", zone.rd(a1 + 8, "I") == zone.rd(a2 + 8, "I") != 0)
    mat = zone.rd(h1, "I")
    check("material name", zw.c_string(zone, zone.rd(mat, "I")) == "gp_test_mat")
    tex = zone.rd(mat + 180, "I")
    img = zone.rd(tex + 12, "I")
    check("image name and size", zw.c_string(zone, zone.rd(img + 44, "I")) == "gp_test_col" and
          zone.rd(img + 20, "H") == 64)
    check("bone name", strings[zone.rd(zone.rd(a1 + 8, "I"), "H")] == "tag_origin")
    surf = zone.rd(a1 + 32, "I")
    verts = zone.rd(surf + 32, "I")
    check("vertex 2 position", struct.unpack_from("<3f", zone.mem[verts >> 28], (verts & 0x0FFFFFFF) + 64) ==
          (0.0, 16.0, 0.0))

    src2 = zw.SrcSpace(zone, strings)
    report2 = {}
    data2 = zw.write_zone(src2, zw.LIST, strings, report=report2)
    s1, s2 = zw.zone_stream(data), zw.zone_stream(data2)
    same = s1 == s2
    if not same:
        diff = next((i for i in range(min(len(s1), len(s2))) if s1[i] != s2[i]), min(len(s1), len(s2)))
        print("  first difference at stream byte %d (lengths %d, %d)" % (diff, len(s1), len(s2)))
    check("rewriting the zone gives the same stream, byte for byte", same)

    import rewrite_zone  # (the tool you run on your own zones, on this one)
    path = os.path.join(tempfile.mkdtemp(prefix="zw_selftest_"), "gp_test_room.ff")
    with open(path, "wb") as f:
        f.write(data)
    lines = []
    same = rewrite_zone.do_zone(path, None, lines)
    print("  " + "\n  ".join(lines))
    check("rewrite_zone.py: same, and the entities surveyed", same and any("'maps/gp_test_room.d3dbsp'" in l
                                                                          for l in lines))
    print("FAILED: %d" % len(FAILS) if FAILS else "all checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
