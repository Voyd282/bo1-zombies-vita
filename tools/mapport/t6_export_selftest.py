"""t6_export_selftest.py - runs t6_export.py on a made-up game in memory (no game data) and checks what it writes.

    python t6_export_selftest.py
"""
import json
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import t6_export as tx  # noqa: E402
import objmesh  # noqa: E402

FAILS = []


def check(what, ok):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


class FakeMem(tx.Memory):
    def __init__(self):
        self.regions = {}
        self.base = 0x400000

    def region(self, start, size):
        self.regions[start] = bytearray(size)

    def _find(self, addr, size):
        for s, b in self.regions.items():
            if s <= addr and addr + size <= s + len(b):
                return b, addr - s
        raise tx.ReadError("unmapped 0x%x" % addr)

    def read(self, addr, size):
        b, o = self._find(addr, size)
        return bytes(b[o:o + size])

    def write(self, addr, data):
        b, o = self._find(addr, len(data))
        b[o:o + len(data)] = data

    def w(self, addr, fmt, *v):
        self.write(addr, struct.pack("<" + fmt, *v))


class Heap:
    def __init__(self, mem, start, size):
        mem.region(start, size)
        self.mem, self.pos = mem, start

    def put(self, data, align=16):
        self.pos = (self.pos + align - 1) // align * align
        a = self.pos
        self.mem.write(a, data)
        self.pos += max(len(data), 1)
        return a

    def s(self, text):
        return self.put(text.encode() + b"\0", 1)


def half_bits(x):
    return struct.unpack("<H", struct.pack("<e", x))[0]


def pack_normal(n):
    """inverse of the game's 10:10:10 unpacking, close enough for a test"""
    out = 0
    for k, c in enumerate(n):
        target = c / 8208.0312 + 3.0
        bits = struct.unpack("<I", struct.pack("<f", target))[0] - 0x40400000
        x = bits & 0x3FF if bits >= 0 else (bits + 0x400) & 0x3FF
        out |= x << (10 * k)
    return out


def make_game():
    mem = FakeMem()
    base = mem.base
    image_size = 0x40000
    mem.region(base, image_size)
    mem.write(base, b"MZ")
    mem.w(base + 0x3C, "I", 0x80)
    mem.write(base + 0x80, b"PE\0\0")
    mem.w(base + 0x80 + 6, "H", 1)
    mem.w(base + 0x80 + 20, "H", 0xE0)
    mem.w(base + 0x80 + 24 + 56, "I", image_size)
    sec = base + 0x80 + 24 + 0xE0
    mem.write(sec, b".data\0\0\0")
    data_va, data_size = 0x1000, 0x30000
    mem.w(sec + 8, "2I", data_size, data_va)
    data = base + data_va
    heap = Heap(mem, 0x10000000, 0x200000)
    heap_name_later = []

    # a decoy run of pointers into the module before the real table
    for i in range(40):
        mem.w(data + 0x100 + 4 * i, "I", data + 0x9000 + 8 * i)
    table = data + 0x400
    stor = {t: data + 0x2000 + 0x800 * t for t in range(tx.POOL_COUNT)}
    xm_pool = data + 0x10000  # big enough for 8 models
    stor[tx.T_XMODEL] = xm_pool
    gfx = data + 0x20000
    stor[tx.T_GFXWORLD] = gfx
    for t in range(tx.POOL_COUNT):
        mem.w(table + 4 * t, "I", stor[t])
    # like the 2026 game: module pointers just before the table, and other world assets named after the map, so
    # the table read 2 or 4 entries early also passes the name test (entry 17 is then the game world or com world)
    for i in range(1, 5):
        mem.w(table - 4 * i, "I", data + 0x100)
    for t in (13, 15):
        mem.w(stor[t], "I", heap_name_later.append(t) or 0)
    sizes = [64] * tx.POOL_COUNT
    sizes[tx.T_XMODEL], sizes[tx.T_MATERIAL], sizes[tx.T_GFXWORLD] = 16, 100, 1
    mem.w(table - 0x3C0, "%dI" % tx.POOL_COUNT, *sizes)

    # images and materials
    def image(name, w, h):
        a = heap.put(bytes(80))
        mem.w(a + 20, "3H", w, h, 1)
        mem.w(a + 26, "2B", 5, 1)
        mem.w(a + 40, "I", 0x1234)
        mem.w(a + 0x48, "2I", heap.s(name), 0xBEEF)
        return a

    def material(name, color, normal=None):
        tex = []
        tex.append(struct.pack("<I4B4xI", tx.COLOR_MAP_HASH, 0, 0, 0, 2, image(color, 256, 256)))
        if normal:
            tex.append(struct.pack("<I4B4xI", 0x11112222, 0, 0, 0, 5, image(normal, 128, 128)))
        tt = heap.put(b"".join(tex))
        a = heap.put(bytes(0x70))
        mem.w(a, "I", heap.s(name))
        mem.w(a + 0x54, "B", len(tex))
        mem.w(a + 0x60, "I", tt)
        return a

    m_floor = material("wpc/~floor_concrete", "floor_concrete_c", "floor_concrete_n")
    m_wall = material("wall_brick", "brick_c")

    # the map: a 2x1 quad floor (material 0) and a wall quad (material 1), in one vertex buffer
    verts = []

    def vert(x, y, z, u, v, n):
        verts.append(struct.pack("<4f4x2HI8x", x, y, z, 1.0, half_bits(u), half_bits(v), pack_normal(n)))

    for (x, y) in ((0, 0), (200, 0), (200, 100), (0, 100)):
        vert(x, y, 0, x / 100.0, y / 100.0, (0, 0, 1))
    for (x, z) in ((0, 0), (200, 0), (200, 120), (0, 120)):
        vert(x, 100, z, x / 100.0, z / 100.0, (0, -1, 0))
    vb = heap.put(b"".join(verts))
    # floor uses vertices 0..3 at offset 0; wall at offset 4*36 with local indices 0..3; one degenerate triangle
    idx = [0, 2, 1, 0, 3, 2, 0, 2, 1, 0, 3, 2, 1, 1, 2]  # (the game's order: clockwise seen from the front)
    ib = heap.put(struct.pack("<%dH" % len(idx), *idx))
    surfs = bytearray()
    for off0, nt, bi, mat in ((0, 2, 0, m_floor), (4 * 36, 3, 6, m_wall)):
        rec = bytearray(80)
        struct.pack_into("<i", rec, 0x0C, off0)
        struct.pack_into("<2H", rec, 0x28, 4, nt)
        struct.pack_into("<iI", rec, 0x2C, bi, mat)
        surfs += rec
    sp = heap.put(bytes(surfs))
    # one static model
    prop = heap.put(bytes(XM))
    mem.w(prop, "I", heap.s("p6_zm_tm_barrel"))
    sm = bytearray(156)
    struct.pack_into("<3f", sm, 4, 50, 60, 0)
    struct.pack_into("<9f", sm, 16, 0, 1, 0, -1, 0, 0, 0, 0, 1)  # yaw 90
    struct.pack_into("<fI", sm, 52, 1.5, prop)
    smp = heap.put(bytes(sm))
    mapname = heap.s("maps/zm_test.d3dbsp")
    mem.w(gfx, "2I", mapname, heap.s("zm_test"))
    for t in heap_name_later:
        mem.w(stor[t], "I", mapname)
    for t in (1, 3):  # plausible first names at +4 in the pools the early reads take for "models"
        mem.w(stor[t] + 4, "I", heap.s("default"))
    mem.w(gfx + 16, "I", 2)
    mem.w(gfx + 0x1A8, "3I", 8, 8 * 36, vb)
    mem.w(gfx + 0x1C4, "2I", len(idx), ib)
    mem.w(gfx + 0x310, "I", 1)
    mem.w(gfx + 0x368, "2I", sp, smp)

    # the model pool: a free head, the first model (defaultvehicle), a free slot, a gun with two bones
    mem.w(xm_pool, "I", xm_pool + 4 + 2 * XM)
    mem.w(xm_pool + 4, "I", heap.s("defaultvehicle"))
    mem.w(xm_pool + 4 + 2 * XM, "I", xm_pool + 4 + 5 * XM)  # free slot -> next free
    gun = xm_pool + 4 + 3 * XM
    gverts = []
    for (x, y, z) in ((0, 0, 0), (10, 0, 0), (10, 2, 0), (0, 2, 0)):
        gverts.append(struct.pack("<4f4x2HI4x", x, y, z, 1.0, half_bits(x / 10.0), half_bits(y / 2.0),
                                  pack_normal((0, 0, 1))))
    gv = heap.put(b"".join(gverts))
    gt = heap.put(struct.pack("<6H", 0, 1, 2, 0, 2, 3))
    vlist = heap.put(struct.pack("<4HI", 64, 4, 0, 2, 0))  # all 4 vertices on bone 1
    xs = bytearray(80)
    struct.pack_into("<BBHHH", xs, 0, 0, 1, 0, 4, 2)
    struct.pack_into("<I", xs, 12, gt)
    struct.pack_into("<I", xs, 32, gv)
    struct.pack_into("<I", xs, 40, vlist)
    xsp = heap.put(bytes(xs))
    m_gun = material("mc/mtl_t6_wpn_smg_mp5", "t6_wpn_smg_mp5_c", "t6_wpn_smg_mp5_n")
    mh = heap.put(struct.pack("<I", m_gun))
    mem.w(gun, "I", heap.s("t6_wpn_smg_mp5_view"))
    mem.w(gun + 4, "3B", 2, 1, 1)
    mem.w(gun + 8, "I", heap.put(struct.pack("<2H", 77, 88)))
    mem.w(gun + 12, "I", heap.put(b"\x01"))
    mem.w(gun + 28, "I", heap.put(struct.pack("<8f", 0, 0, 0, 1, 0, 0, 0, 1) + struct.pack("<8f", 0, 0, 0, 1, 5, 0, 0, 1)))
    mem.w(gun + 32, "2I", xsp, mh)
    mem.w(gun + 44, "2H", 1, 0)
    # a prop model in the pool too (not gun-like)
    mem.w(xm_pool + 4 + 4 * XM, "I", heap.s("p6_zm_tm_barrel"))
    return mem


XM = tx.XMODEL_SIZE


def main():
    mem = make_game()
    out = tempfile.mkdtemp(prefix="t6x_")
    logs = []
    addr, pools, sizes = tx.find_pools(mem, mem.base, log=logs.append)
    check("found the real asset table, not the decoys", addr == mem.base + 0x1000 + 0x400)
    check("the early reads were candidates too and were turned down",
          sum("map world no" in l for l in logs) >= 2)
    check("pool sizes read", sizes is not None and sizes[tx.T_XMODEL] == 16)
    check("map export runs", tx.main(["map", out], mem=mem) == 0)
    obj = os.path.join(out, "zm_test.obj")
    m = objmesh.read_obj(obj)
    check("map: 4 triangles (degenerate dropped)", m.ntris == 4)
    check("map: 8 vertices", len(m.pos) == 8)
    check("map: bounds 0..200, 0..100, 0..120",
          tuple(m.pos.min(0)) == (0, 0, 0) and tuple(m.pos.max(0)) == (200, 100, 120))
    check("map: two materials", sorted(m.materials) == ["floor_concrete", "wall_brick"])
    mtl = open(os.path.join(out, "zm_test.mtl")).read()
    check("mtl: colour maps as _images/<name>.png", "map_Kd _images/floor_concrete_c.png" in mtl and
          "map_Kd _images/brick_c.png" in mtl and "# normal floor_concrete_n" in mtl)
    text = open(obj).read()
    check("map: uvs and normals written", "vt 2.000000 0.000000" in text and "vn 0.0000 0.0000 1.0000" in text)
    # winding: the floor triangle should face up (z normal positive) after the reversal
    p = m.pos
    t = m.tri_v[0]
    import numpy as np
    nz = np.cross(p[t[1]] - p[t[0]], p[t[2]] - p[t[0]])[2]
    check("map: floor faces up after turning the game's winding round", nz > 0)
    props = objmesh.read_map_models(os.path.join(out, "zm_test.map")) if hasattr(objmesh, "read_map_models") else None
    maptext = open(os.path.join(out, "zm_test.map")).read()
    check("map: prop written with yaw 90 and scale 1.5",
          '"model" "p6_zm_tm_barrel"' in maptext and '"angles" "0.0000 90.0000 0.0000"' in maptext and
          '"modelscale" "1.5"' in maptext and '"origin" "50.0000 60.0000 0.0000"' in maptext)
    imgs = open(os.path.join(out, "zm_test_images.txt")).read().splitlines()
    check("images listed (3)", len([l for l in imgs if not l.startswith("#")]) == 3 and
          any(l.startswith("floor_concrete_c 256 256 5 1") for l in imgs))
    if props is not None:
        check("objmesh reads the props", len(props) == 1)

    check("guns list runs", tx.main(["guns", out], mem=mem) == 0)
    gl = open(os.path.join(out, "guns_list.txt")).read()
    check("guns list: the gun and not the barrel or the free slot",
          "t6_wpn_smg_mp5_view 2 1" in gl and "barrel" not in gl and "defaultvehicle" not in gl)
    check("gun export runs", tx.main(["guns", out, "--export", "t6_wpn_smg_mp5_view"], mem=mem) == 0)
    g = objmesh.read_obj(os.path.join(out, "t6_wpn_smg_mp5_view.obj"))
    check("gun: 2 triangles, 4 vertices", g.ntris == 2 and len(g.pos) == 4)
    sk = json.load(open(os.path.join(out, "t6_wpn_smg_mp5_view_skin.json")))
    check("gun skin: 2 bones, parent list, base pose, bone ids",
          sk["bones"] == 2 and sk["parents"] == [1] and sk["bone_name_ids"] == [77, 88] and
          sk["base_pose"][1]["trans"] == [5.0, 0.0, 0.0])
    check("gun skin: all 4 vertices on bone 1",
          sk["surfaces"][0]["vertex_bones"] == [[[1, 1.0]]] * 4)
    gm = open(os.path.join(out, "t6_wpn_smg_mp5_view.mtl")).read()
    check("gun mtl: colour and normal map", "map_Kd _images/t6_wpn_smg_mp5_c.png" in gm and
          "# normal t6_wpn_smg_mp5_n" in gm)
    check("normal unpacking round trip", all(abs(a - b) < 0.01 for a, b in zip(
        tx.unpack_normal(pack_normal((0.6, 0.0, 0.8))), (0.6, 0.0, 0.8))))
    print()
    print("%d checks failed" % len(FAILS) if FAILS else "all checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
