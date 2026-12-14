"""build_testroom.py - map builder step 2: an original walkable room, written into a converted map's zone with no Mod
Tools.

    py -3 -I tools\\builder\\build_testroom.py C:\\path\\to\\zone\\Common\\zombie_cod5_prototype.ff --out testroom.ff

The room replaces the map's world where the players start, so the map's lighting, sun, light grid, probes, entities,
scripts and AI paths stay valid. What changes:
  - drawing (gfxworld): every world surface and static model of the map goes; the room's surfaces come in (floor,
    walls, ceiling, a crate and a pillar), with new vertices and indices, in every visibility cell, and the map's
    brush models (doors and the like) draw nothing;
  - collision (clipmap): the map's leafs all point at one new brush node holding the room's brushes, so the walls,
    floor, crate and pillar are solid and nothing else is; the map's static models, dynamic props and brush models
    collide no more;
  - textures: four original textures made here (concrete floor, brick walls, plaster ceiling, wooden crate), as
    images inside the zone, on materials copied from the map's floor material under new names. --map-textures keeps
    the map's floor material on everything instead.
The start point comes from the map's entities (the zombie start structs, else info_player_start); --origin x y z
overrides it. Run with --keep-props to keep the map's static models and props (a test of the room alone).
Step 3: --rooms 2x2 builds a grid of rooms (512 units each) joined by doorways instead, the start room around the
start points, with a crate and a pillar in the far rooms.

Read-only on the source zone. The new zone goes to --out; to try it, back up the map's .ff and copy the new one in its
place (same name), then load the map (FREE ROAM holds the zombies back). The report (--report) holds numbers and names
only.
"""
import argparse
import collections
import math
import os
import random
import re
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zw  # noqa: E402
import paths  # noqa: E402
from zw import K_INLINE, K_INSERT, K_OFFSET, K_ALIAS  # noqa: E402

VERSION_WORLD_COMPACT = 0x20000
D3DFMT_R5G6B5 = 23
TEX = 128  # texture size (texels) and the world units one texture covers
ROOM_MIN = 768.0
ROOM_MARGIN = 192.0
ROOM_HEIGHT = 256.0
WALL = 16.0
SURF = 80  # GfxSurface
BRUSH = 96  # cbrush_t
NODE = 20  # cLeafBrushNode_t
LEAF = 44  # cLeaf_t
AXES = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]


class Report:
    def __init__(self):
        self.lines = []

    def __call__(self, text=""):
        self.lines.append(text)
        print(text)


# ------------------------------------------------------------------------------------------------ small helpers
def vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def norm(a):
    n = math.sqrt(dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else (0.0, 0.0, 0.0)


def unpack_normal(b):
    """a PackedUnitVec's direction (bytes around 127; the scale in the 4th byte does not change the direction)"""
    return norm((b[0] - 127.0, b[1] - 127.0, b[2] - 127.0))


def r_hash(name):
    """the engine's name hash (R_HashString)"""
    h = 0
    for c in name.encode("latin-1"):
        h = ((c | 0x20) ^ (33 * h)) & 0xFFFFFFFF
    return h


def extend_array(src, field, old_count, elem, extra=b""):
    """a new array in place of the one at field: the old records (their pointers with them) then extra. Every pointer
    that pointed into the old array points into the new one, so offsets to its records stay right. -> new address"""
    old = src.ptr(field)
    size = old_count * elem
    new = src.put((src.read(old, size) if old and size else b"") + extra, 16)
    if old and size:
        for f in src.ptrs_in(old, size):
            src.ptrs[new + (f - old)] = src.ptrs[f]
            src.meta[new + (f - old)] = src.meta.get(f, (K_INLINE, None))
        for f, t in list(src.ptrs.items()):
            if old <= t < old + size:
                src.ptrs[f] = new + (t - old)
                src.wr(f, "I", src.ptrs[f])
        for f, (k, s) in list(src.meta.items()):
            if isinstance(s, int) and old <= s < old + size:
                src.meta[f] = (k, new + (s - old))
        src._keys = None
    else:
        src.set_ptr(field, new, K_INLINE)
    return new


# ------------------------------------------------------------------------------------------------ original textures
def _noise(rng, cells):
    """tileable value noise: a function (u, v) in texels -> 0..1"""
    grid = [[rng.random() for _ in range(cells)] for _ in range(cells)]
    step = TEX / float(cells)

    def at(x, y):
        gx, gy = x / step, y / step
        x0, y0 = int(gx) % cells, int(gy) % cells
        x1, y1 = (x0 + 1) % cells, (y0 + 1) % cells
        fx, fy = gx - int(gx), gy - int(gy)
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        a = grid[y0][x0] + (grid[y0][x1] - grid[y0][x0]) * fx
        b = grid[y1][x0] + (grid[y1][x1] - grid[y1][x0]) * fx
        return a + (b - a) * fy
    return at


def make_texture(kind, seed=1):
    """[(r, g, b)] for TEX x TEX texels, rows top to bottom"""
    rng = random.Random("%s/%d" % (kind, seed))
    big, small = _noise(rng, 8), _noise(rng, 32)
    out = []
    for y in range(TEX):
        for x in range(TEX):
            n = 0.6 * big(x, y) + 0.4 * small(x, y)
            grain = rng.random() * 0.08
            if kind == "floor":  # concrete slabs, a joint every 64 texels
                v = 0.42 + 0.22 * n + grain
                if x % 64 in (0, 63) or y % 64 in (0, 63):
                    v *= 0.55
                c = (v, v * 0.98, v * 0.94)
            elif kind == "wall":  # bricks 32 x 16 texels, every other row shifted by half a brick
                row = y // 16
                bx = (x + (16 if row % 2 else 0)) % 32
                if y % 16 in (0, 15) or bx in (0, 31):
                    v = 0.62 + 0.1 * n + grain
                    c = (v, v * 0.97, v * 0.9)
                else:
                    tint = 0.85 + 0.3 * _noise(random.Random("b%d/%d" % (row, (x + (16 if row % 2 else 0)) // 32)), 2)(0, 0)
                    v = (0.42 + 0.18 * n + grain) * tint
                    c = (v * 1.15, v * 0.55, v * 0.42)
            elif kind == "ceiling":  # plaster
                v = 0.74 + 0.12 * n + grain * 0.5
                c = (v, v * 0.98, v * 0.95)
            else:  # crate: planks across, a frame round the edge
                plank = y // 32
                v = 0.45 + 0.15 * n + 0.1 * math.sin((x + plank * 37) * 0.35 + 6 * n) + grain
                if y % 32 in (0, 31):
                    v *= 0.5
                if x < 10 or x > 117 or y < 10 or y > 117:
                    v *= 0.75
                c = (v * 1.1, v * 0.78, v * 0.48)
            out.append(tuple(min(max(ch, 0.0), 1.0) for ch in c))
    return out


def r5g6b5(texels):
    data = bytearray()
    for r, g, b in texels:
        # (the Vita build reads these 16 bits with blue on top: red-brown bricks came out blue in Vita3K)
        data += struct.pack("<H", (int(b * 31 + 0.5) << 11) | (int(g * 63 + 0.5) << 5) | int(r * 31 + 0.5))
    return bytes(data)


# ------------------------------------------------------------------------------------------------ the room's shapes
def plan_room(spawns, origin=None):
    """(bounds, boxes) - boxes: (name, mins, maxs, material, [visible face axes])"""
    pts = [origin] if origin else spawns
    x0, x1 = min(p[0] for p in pts) - ROOM_MARGIN, max(p[0] for p in pts) + ROOM_MARGIN
    y0, y1 = min(p[1] for p in pts) - ROOM_MARGIN, max(p[1] for p in pts) + ROOM_MARGIN
    if x1 - x0 < ROOM_MIN:
        c = (x0 + x1) / 2
        x0, x1 = c - ROOM_MIN / 2, c + ROOM_MIN / 2
    if y1 - y0 < ROOM_MIN:
        c = (y0 + y1) / 2
        y0, y1 = c - ROOM_MIN / 2, c + ROOM_MIN / 2
    x0, y0, x1, y1 = math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)
    floor = math.floor(min(p[2] for p in pts)) - 2
    top = max(floor + ROOM_HEIGHT, math.ceil(max(p[2] for p in pts)) + 128)
    W = WALL
    boxes = [
        ("floor", (x0 - W, y0 - W, floor - W), (x1 + W, y1 + W, floor), "floor", [(0, 0, 1)]),
        ("ceiling", (x0 - W, y0 - W, top), (x1 + W, y1 + W, top + W), "ceiling", [(0, 0, -1)]),
        ("wall -x", (x0 - W, y0, floor), (x0, y1, top), "wall", [(1, 0, 0)]),
        ("wall +x", (x1, y0, floor), (x1 + W, y1, top), "wall", [(-1, 0, 0)]),
        ("wall -y", (x0, y0 - W, floor), (x1, y0, top), "wall", [(0, 1, 0)]),
        ("wall +y", (x0, y1, floor), (x1, y1 + W, top), "wall", [(0, -1, 0)]),
    ]
    # the crate and the pillar go to the two quarter-points of the room farthest from every start point
    cx, cy, qx, qy = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 4, (y1 - y0) / 4
    spots = [(cx + sx * qx, cy + sy * qy) for sx in (-1, 1) for sy in (-1, 1)]
    spots.sort(key=lambda s: -min(math.hypot(s[0] - p[0], s[1] - p[1]) for p in pts))
    (ax, ay), (bx, by) = spots[0], spots[1]
    sides = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]
    boxes.append(("crate", (ax - 32, ay - 32, floor), (ax + 32, ay + 32, floor + 48), "crate", sides + [(0, 0, 1)]))
    boxes.append(("pillar", (bx - 16, by - 16, floor), (bx + 16, by + 16, top), "wall", sides))
    return ((x0, y0, floor), (x1, y1, top)), boxes


ROOM_SIZE = 512.0  # (--rooms: each room of the grid, inside its walls)
DOOR_WIDTH, DOOR_HEIGHT = 96.0, 160.0


def plan_rooms(spawns, cols, rows, origin=None):
    """(bounds, boxes) for a grid of cols x rows rooms joined by doorways, the start room (0, 0) around the start
    points; every wall is a solid box, and only faces that can be seen are drawn"""
    pts = [origin] if origin else spawns
    cx, cy = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    spread = max(max(p[k] for p in pts) - min(p[k] for p in pts) for k in range(2))
    if spread + 2 * 64 > ROOM_SIZE:
        raise zw.BuildError("the start points spread over %.0f units, more than one %.0f-unit room holds" % (
            spread, ROOM_SIZE))
    x0, y0 = math.floor(cx - ROOM_SIZE / 2), math.floor(cy - ROOM_SIZE / 2)
    x1, y1 = x0 + cols * ROOM_SIZE, y0 + rows * ROOM_SIZE
    floor = math.floor(min(p[2] for p in pts)) - 2
    top = max(floor + ROOM_HEIGHT, math.ceil(max(p[2] for p in pts)) + 128)
    W, T = WALL, WALL  # (outer walls outside the grid, inner walls centred on the room edges)
    door_top = floor + DOOR_HEIGHT
    boxes = [
        ("floor", (x0 - W, y0 - W, floor - W), (x1 + W, y1 + W, floor), "floor", [(0, 0, 1)]),
        ("ceiling", (x0 - W, y0 - W, top), (x1 + W, y1 + W, top + W), "ceiling", [(0, 0, -1)]),
        ("wall -x", (x0 - W, y0, floor), (x0, y1, top), "wall", [(1, 0, 0)]),
        ("wall +x", (x1, y0, floor), (x1 + W, y1, top), "wall", [(-1, 0, 0)]),
        ("wall -y", (x0, y0 - W, floor), (x1, y0, top), "wall", [(0, 1, 0)]),
        ("wall +y", (x0, y1, floor), (x1, y1 + W, top), "wall", [(0, -1, 0)]),
    ]

    def inner_wall(name, axis, line, a, b):
        """a wall on the line x = line (axis 0) or y = line (axis 1) from a to b along the other axis, with a doorway in
        its middle: two pieces and a lintel above the doorway"""
        d0, d1 = (a + b) / 2 - DOOR_WIDTH / 2, (a + b) / 2 + DOOR_WIDTH / 2
        n = (1, 0, 0) if axis == 0 else (0, 1, 0)
        m = (-n[0], -n[1], 0)
        jamb_lo = (0, 1, 0) if axis == 0 else (1, 0, 0)  # (the piece before the door shows its end to the doorway)
        jamb_hi = (0, -1, 0) if axis == 0 else (-1, 0, 0)

        def box(lo_along, hi_along, z0, z1):
            if axis == 0:
                return (line - T / 2, lo_along, z0), (line + T / 2, hi_along, z1)
            return (lo_along, line - T / 2, z0), (hi_along, line + T / 2, z1)
        out = []
        mn, mx = box(a, d0, floor, top)
        out.append((name + " a", mn, mx, "wall", [n, m, jamb_lo]))
        mn, mx = box(d1, b, floor, top)
        out.append((name + " b", mn, mx, "wall", [n, m, jamb_hi]))
        mn, mx = box(d0, d1, door_top, top)
        out.append((name + " lintel", mn, mx, "wall", [n, m, (0, 0, -1)]))
        return out

    for i in range(1, cols):  # walls between columns: x = const, one piece per row
        x = x0 + i * ROOM_SIZE
        for j in range(rows):
            a = y0 + j * ROOM_SIZE + (T / 2 if j > 0 else 0)
            b = y0 + (j + 1) * ROOM_SIZE - (T / 2 if j < rows - 1 else 0)
            boxes += inner_wall("wall x%d r%d" % (i, j), 0, x, a, b)
    for j in range(1, rows):  # walls between rows: y = const, one piece per column (these run through the crossings)
        y = y0 + j * ROOM_SIZE
        for i in range(cols):
            boxes += inner_wall("wall y%d c%d" % (j, i), 1, y, x0 + i * ROOM_SIZE, x0 + (i + 1) * ROOM_SIZE)
    # a crate in the room farthest from the start and a pillar in the next one, to walk round
    sides = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]
    others = sorted(((i, j) for i in range(cols) for j in range(rows) if (i, j) != (0, 0)), key=lambda r: -(r[0] + r[1]))
    for k, (i, j) in enumerate(others[:2]):
        rx, ry = x0 + (i + 0.5) * ROOM_SIZE, y0 + (j + 0.5) * ROOM_SIZE
        if k == 0:
            boxes.append(("crate", (rx - 32, ry - 32, floor), (rx + 32, ry + 32, floor + 48), "crate", sides + [(0, 0, 1)]))
        else:
            boxes.append(("pillar", (rx - 16, ry - 16, floor), (rx + 16, ry + 16, top), "wall", sides))
    return ((x0, y0, floor), (x1, y1, top)), boxes


def face_quad(mins, maxs, n):
    """the 4 corners of a box face with outward normal n, counter-clockwise seen from outside"""
    (x0, y0, z0), (x1, y1, z1) = mins, maxs
    if n == (0, 0, 1):
        return [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    if n == (0, 0, -1):
        return [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)]
    if n == (1, 0, 0):
        return [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]
    if n == (-1, 0, 0):
        return [(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)]
    if n == (0, 1, 0):
        return [(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)]
    return [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]


def tex_coord(p, n):
    if n[2]:
        return (p[0] / TEX, -p[1] / TEX)
    if n[0]:
        return (p[1] / TEX * n[0], -p[2] / TEX)
    return (-p[0] / TEX * n[1], -p[2] / TEX)


# ------------------------------------------------------------------------------------------------ reading the map
def find_assets(assets):
    gw = cm = me = None
    for t, h in assets:
        if t == zw.ASSET_GFXWORLD:
            gw = h
        elif t in (zw.ASSET_CLIPMAP, zw.ASSET_CLIPMAP_PVS):
            cm = h
        elif t == zw.ASSET_MAPENTS:
            me = h
    return gw, cm, me


def parse_entities(text):
    ents = []
    for block in re.findall(r"\{([^{}]*)\}", text):
        ents.append(dict(re.findall(r'"([^"]*)"\s+"([^"]*)"', block)))
    return ents


def start_points(ents):
    def origin(e):
        try:
            return tuple(float(v) for v in e["origin"].split())
        except (KeyError, ValueError):
            return None
    for what, test in (("zombie start structs (initial_spawn_points)",
                        lambda e: e.get("targetname") == "initial_spawn_points"),
                       ("info_player_start", lambda e: e.get("classname") == "info_player_start")):
        pts = [origin(e) for e in ents if test(e)]
        pts = [p for p in pts if p and len(p) == 3]
        if pts:
            return what, pts
    return None, []


class World:
    """the source map's world geometry, read once"""

    def __init__(self, src, gw, rep):
        self.src, self.gw = src, gw
        self.compact = bool(src.version & VERSION_WORLD_COMPACT)
        self.stride = 36 if self.compact else 44
        self.o_color, self.o_tex, self.o_lmap, self.o_normal = (12, 16, 24, 32) if self.compact else (16, 20, 28, 36)
        self.vcount = src.rd(gw + 500, "I")
        self.verts = src.read(src.ptr(gw + 504), self.vcount * self.stride)
        icount = src.rd(gw + 528, "I")
        self.indices = struct.unpack("<%dH" % icount, src.read(src.ptr(gw + 532), 2 * icount))
        self.surfaces = src.ptr(gw + 924)
        self.static_count = src.rd(gw + 844, "I")
        self.lit = (src.rd(gw + 848, "I"), src.rd(gw + 852, "I"))  # the opaque lit surfaces (decals follow them)
        rep("world: %d vertices of %d bytes, %d indices, %d static surfaces of %d" % (
            self.vcount, self.stride, icount, self.static_count, src.rd(gw + 16, "i")))

    def pos(self, v):
        return struct.unpack_from("<3f", self.verts, v * self.stride)

    def packed(self, v):
        return self.verts[v * self.stride + self.o_normal:v * self.stride + self.o_normal + 4]

    def surf(self, s):
        a = self.surfaces + SURF * s
        src = self.src
        return dict(addr=a, first=src.rd(a + 28, "i"), vc=src.rd(a + 32, "H"), tc=src.rd(a + 34, "H"),
                    base=src.rd(a + 36, "i"), layer=src.rd(a + 12, "i"), himip=src.rd(a + 40, "f"),
                    stream2=src.rd(a + 44, "i"))

    def material_name(self, s):
        m = self.src.ptr(self.surf(s)["addr"] + 48)
        if not m or not self.src.ptr(m):
            return "?"
        return self.src.string(self.src.ptr(m)).decode("latin-1")[:-1]

    def triangles(self):
        """(surface, v0, v1, v2) of the static surfaces"""
        for s in range(self.static_count):
            d = self.surf(s)
            for t in range(d["tc"]):
                k = d["base"] + 3 * t
                if k + 2 >= len(self.indices):
                    break
                yield s, d["first"] + self.indices[k], d["first"] + self.indices[k + 1], d["first"] + self.indices[k + 2]


def survey(world, spawn, rep):
    """the winding the map's triangles use, a packed normal for each axis, and the floor triangle under the start"""
    winding = collections.Counter()
    floors = []
    for s, a, b, c in world.triangles():
        pa, pb, pc = world.pos(a), world.pos(b), world.pos(c)
        fn = cross(vsub(pb, pa), vsub(pc, pa))
        vn = norm(tuple(sum(x) for x in zip(unpack_normal(world.packed(a)), unpack_normal(world.packed(b)),
                                             unpack_normal(world.packed(c)))))
        ln = math.sqrt(dot(fn, fn))
        if ln < 1e-4:
            continue
        d = dot(fn, vn) / ln
        if abs(d) > 0.9:
            winding[1 if d > 0 else -1] += 1
        if vn[2] > 0.9 and abs(fn[2]) / ln > 0.9:
            floors.append((s, a, b, c))
    sign = 1 if winding[1] >= winding[-1] else -1
    agree = winding[sign] / float(max(sum(winding.values()), 1))
    rep("winding: %s on %.1f%% of the map's triangles (face normal against vertex normals)" % (
        "counter-clockwise" if sign > 0 else "clockwise", 100 * agree))
    if agree < 0.8:
        rep("  WARNING: the map's triangles disagree on their winding; the room's faces may show from the wrong side")

    by_axis = {ax: collections.Counter() for ax in AXES}
    for v in range(world.vcount):
        p = world.packed(v)
        n = unpack_normal(p)
        for ax in AXES:
            if dot(n, ax) > 0.995:
                o = v * world.stride
                extra = b"" if world.compact else world.verts[o + 12:o + 16] + world.verts[o + 40:o + 44]
                by_axis[ax][(bytes(p), extra)] += 1
    normals = {}
    fourth = collections.Counter(p[3] for c in by_axis.values() for (p, e) in c for _ in [0])
    for ax in AXES:
        if by_axis[ax]:
            normals[ax] = by_axis[ax].most_common(1)[0][0]
        else:  # (none in the map: made from the axis, with the 4th byte the map's normals use most)
            p = bytes([int(round(127 + 127 * c)) for c in ax] + [fourth.most_common(1)[0][0] if fourth else 0])
            normals[ax] = (p, b"" if world.compact else bytes(8))
            rep("  normal for axis %s: none in the map, made one" % (ax,))
    rep("normals: %s" % ", ".join("%s=%s" % ("".join("+-"[c < 0] + "xyz"[i] for i, c in enumerate(ax) if c),
                                              normals[ax][0].hex()) for ax in AXES))

    # the floor triangle under the start point: the highest one at or below it that holds its x, y
    best = None
    for s, a, b, c in floors:
        pa, pb, pc = world.pos(a), world.pos(b), world.pos(c)
        det = (pb[1] - pc[1]) * (pa[0] - pc[0]) + (pc[0] - pb[0]) * (pa[1] - pc[1])
        if abs(det) < 1e-6:
            continue
        l1 = ((pb[1] - pc[1]) * (spawn[0] - pc[0]) + (pc[0] - pb[0]) * (spawn[1] - pc[1])) / det
        l2 = ((pc[1] - pa[1]) * (spawn[0] - pc[0]) + (pa[0] - pc[0]) * (spawn[1] - pc[1])) / det
        l3 = 1 - l1 - l2
        inside = min(l1, l2, l3) >= -0.001
        z = l1 * pa[2] + l2 * pb[2] + l3 * pc[2]
        if not inside:
            cxy = ((pa[0] + pb[0] + pc[0]) / 3, (pa[1] + pb[1] + pc[1]) / 3)
            miss = math.hypot(cxy[0] - spawn[0], cxy[1] - spawn[1])
            l1 = l2 = l3 = 1 / 3.0
            z = (pa[2] + pb[2] + pc[2]) / 3
        else:
            miss = 0.0
        if z > spawn[2] + 8:
            continue
        d = world.surf(s)
        # a decal or blend layer draws see-through over the floor under it, so only an opaque lit surface will do
        lit = world.lit[0] <= s < world.lit[1]
        mname = world.material_name(s).lower()
        alpha = world.verts[a * world.stride + world.o_color + 3]
        bad = (not lit) + ("decal" in mname or "blend" in mname)
        score = (bad, miss, spawn[2] - z, alpha != 255, d["stream2"] != -1, d["vc"] < 4)
        if best is None or score < best[0]:
            best = (score, s, (a, b, c), (l1, l2, l3))
    if best is None:
        raise zw.BuildError("no floor triangle in the map at or below the start point")
    (bad, miss, below, _, _, _), s, (a, b, c), (l1, l2, l3) = best
    lmap = tuple(sum(w * struct.unpack_from("<f", world.verts, v * world.stride + world.o_lmap + 4 * k)[0]
                     for w, v in ((l1, a), (l2, b), (l3, c))) for k in range(2))
    # the room is solid: the vertex color keeps the map's tint but is always fully opaque
    color = world.verts[a * world.stride + world.o_color:a * world.stride + world.o_color + 3] + b"\xff"
    rep("template: surface %d (%s, %s), %.0f units below the start%s, lightmap coordinate (%.4f, %.4f), color %s" % (
        s, world.material_name(s), "opaque lit" if world.lit[0] <= s < world.lit[1] else "NOT in the lit range",
        below, "" if miss == 0 else " (nearest floor, %.0f units away)" % miss, lmap[0], lmap[1], color.hex()))
    if bad:
        rep("  WARNING: no opaque lit floor near the start; the room may draw see-through")
    return sign, normals, s, lmap, bytes(color)


# ------------------------------------------------------------------------------------------------ materials, images
def make_image(src, lm_image, semantic, name, pixels, width, height):
    img = src.put(src.read(lm_image, 52), 4)
    ld_src = src.ptr(lm_image)
    load = src.alloc(12 + len(pixels), 4)
    src.wr(load + 0, "B", 1)  # one level
    src.wr(load + 1, "B", src.rd(ld_src + 1, "B"))  # (the lightmap's flags)
    src.wr(load + 4, "i", D3DFMT_R5G6B5)
    src.wr(load + 8, "i", len(pixels))
    m, o = src.region(load + 12)
    m[o:o + len(pixels)] = pixels
    src.set_ptr(img + 0, load, K_INLINE)
    src.wr(img + 5, "B", semantic)
    src.wr(img + 12, "I", len(pixels))
    src.wr(img + 16, "I", len(pixels))
    src.wr(img + 20, "H", width)
    src.wr(img + 22, "H", height)
    src.wr(img + 24, "H", 1)
    src.wr(img + 26, "B", 1)
    if src.rd(lm_image + 28, "I") == src.rd(ld_src + 8, "i"):
        src.wr(img + 28, "I", len(pixels))
    src.set_ptr(img + 44, src.cstr(name), K_INLINE)
    src.wr(img + 48, "I", r_hash(name))
    return img


def clone_material(src, template, name, image):
    """the template material under a new name, its color maps showing image (inserted by the first)"""
    mat = src.put(src.read(template, 192), 4)
    for f in src.ptrs_in(template, 192):
        kind, slot = src.meta.get(f, (K_INLINE, None))
        if kind == K_INSERT:  # (written with the template: refer to it)
            kind = K_ALIAS
        elif kind == K_INLINE and f - template == 176:  # (the technique set, written whole with the template:
            kind, slot = K_ALIAS, f  # refer to the template's field, or the engine adds the same asset twice)
        src.ptrs[mat + (f - template)] = src.ptrs[f]
        src.meta[mat + (f - template)] = (kind, slot)
    src._keys = None
    src.set_ptr(mat + 0, src.cstr(name), K_INLINE)
    count = src.rd(template + 170, "B")
    table_src = src.ptr(template + 180)
    table = src.put(src.read(table_src, 16 * count), 4)
    replaced = 0
    for i in range(count):
        f = table_src + 16 * i + 12
        nf = table + 16 * i + 12
        if src.rd(table_src + 16 * i + 7, "B") == 2:  # a color map
            if replaced:
                src.set_ptr(nf, image, K_ALIAS, "img/" + name)
            else:
                src.set_ptr(nf, image, K_INSERT, "img/" + name)
            replaced += 1
        elif f in src.ptrs:  # another map (normal, specular...): the template's own image, never a second copy
            kind, slot = src.meta.get(f, (K_INLINE, None))
            if kind == K_INSERT:
                kind = K_ALIAS
            elif kind == K_INLINE:  # (written whole with the template: the field that then holds its pointer)
                kind, slot = K_ALIAS, f
            src.set_ptr(nf, src.ptrs[f], kind, slot)
    src.set_ptr(mat + 180, table, K_INLINE)
    return mat, replaced


# ------------------------------------------------------------------------------------------------ the build
def build(data, name, origin=None, map_textures=False, keep_props=False, rep=print, rooms=None, zombies=False):
    t0 = time.time()
    zone, assets, strings = zw.read_zone(data, name)
    src = zw.SrcSpace(zone, strings)
    gw, cm, me = find_assets(assets)
    if not gw or not cm:
        raise zw.BuildError("this zone has no gfxworld or clipmap: build the room into a map's zone")
    me = me or src.ptr(cm + 172)
    rep("read %s in %.0f s: %d assets, gfxworld '%s'" % (name, time.time() - t0, len(assets), src.string(src.ptr(gw))[:-1].decode("latin-1")))

    # ---- the start point
    ents = parse_entities(src.string(src.ptr(me + 4)).decode("latin-1")) if me and src.ptr(me + 4) else []
    what, spawns = start_points(ents)
    if origin:
        rep("start point: %s (given)" % (origin,))
    elif spawns:
        rep("start points: %d from the %s: %s" % (len(spawns), what, "; ".join("%.0f %.0f %.0f" % p for p in spawns)))
    else:
        raise zw.BuildError("no start point among the map's %d entities: give one with --origin x y z" % len(ents))
    spawn0 = origin or min(spawns, key=lambda p: p[2])
    if rooms and rooms != (1, 1):
        (rmin, rmax), boxes = plan_rooms(spawns, rooms[0], rooms[1], origin)
        rep("rooms: %d x %d of %.0f units joined by %.0f x %.0f doorways, %d solid boxes" % (
            rooms[0], rooms[1], ROOM_SIZE, DOOR_WIDTH, DOOR_HEIGHT, len(boxes)))
    else:
        (rmin, rmax), boxes = plan_room(spawns, origin)
    rep("room: %.0f %.0f %.0f to %.0f %.0f %.0f (%.0f x %.0f, %.0f high)" % (
        rmin + rmax + (rmax[0] - rmin[0], rmax[1] - rmin[1], rmax[2] - rmin[2])))

    # ---- what the map's world gives the room
    world = World(src, gw, rep)
    sign, normals, ts, lmap, color = survey(world, spawn0, rep)
    tsurf = world.surf(ts)
    tmat = src.ptr(tsurf["addr"] + 48)
    tmat_name = src.string(src.ptr(tmat)).decode("latin-1")[:-1] if src.ptr(tmat) else "?"
    rep("template material: %s (lightmap %d, probe %d, light %d, flags %d)" % (
        tmat_name, src.rd(tsurf["addr"] + 52, "b"), src.rd(tsurf["addr"] + 53, "B"), src.rd(tsurf["addr"] + 54, "B"),
        src.rd(tsurf["addr"] + 55, "B")))
    surf_tail = src.read(tsurf["addr"] + 52, 4)

    # ---- materials
    kinds = ["floor", "wall", "ceiling", "crate"]
    mats = {}  # kind -> (target, kind of pointer, slot) for the first use, then aliases
    new_mats = []
    if map_textures:
        kind_, slot = src.meta.get(tsurf["addr"] + 48, (K_ALIAS, None))
        if kind_ == K_INSERT:
            kind_ = K_ALIAS
        for k in kinds:
            mats[k] = (tmat, kind_, slot)
        rep("textures: the map's own material %s on every face" % tmat_name)
    else:
        lm = src.ptr(gw + 360)
        lm_image = None
        for i in range(src.rd(gw + 356, "i") if lm else 0):
            for k in range(3):
                img = src.ptr(lm + 12 * i + 4 * k)
                if img and src.ptr(img) and src.rd(src.ptr(img) + 4, "i") == D3DFMT_R5G6B5:
                    lm_image = lm_image or img
        if lm_image is None:
            raise zw.BuildError("no R5G6B5 lightmap image in the map to model the new images on: use --map-textures")
        table = src.ptr(tmat + 180)
        color_image = None
        for i in range(src.rd(tmat + 170, "B")):
            if src.rd(table + 16 * i + 7, "B") == 2 and src.ptr(table + 16 * i + 12):
                color_image = src.ptr(table + 16 * i + 12)
                break
        semantic = src.rd(color_image + 5, "B") if color_image else 2
        for k in kinds:
            nm = "gp_testroom_" + k
            pixels = r5g6b5(make_texture(k))
            img = make_image(src, lm_image, semantic, nm, pixels, TEX, TEX)
            mat, replaced = clone_material(src, tmat, nm, img)
            if not replaced:
                raise zw.BuildError("the template material %s has no color map to replace: use --map-textures" % tmat_name)
            new_mats.append((k, mat, len(pixels)))
            mats[k] = (mat, K_ALIAS, "mat/" + nm)
        rep("textures: 4 original %dx%d R5G6B5 images on copies of %s (color maps replaced: %d)" % (
            TEX, TEX, tmat_name, replaced))
        # the new materials go into the world's material list (written before the surfaces): inserted there
        mm_count = src.rd(gw + 628, "i")
        mm = extend_array(src, gw + 632, mm_count, 8, bytes(8 * len(new_mats)))
        for i, (k, mat, size) in enumerate(new_mats):
            e = mm + 8 * (mm_count + i)
            src.set_ptr(e, mat, K_INSERT, "mat/gp_testroom_" + k)
            src.wr(e + 4, "i", size)
        src.wr(gw + 628, "i", mm_count + len(new_mats))

    # ---- the room's surfaces and vertices, one quad each, grouped by material
    faces = []
    for bname, mins, maxs, mk, axes in boxes:
        for ax in axes:
            faces.append((kinds.index(mk), mk, bname, face_quad(mins, maxs, ax), ax))
    faces.sort(key=lambda f: f[0])
    S = len(faces)
    vbytes, ibytes = bytearray(), bytearray()
    surfs = src.alloc(SURF * S, 16)
    order = (0, 1, 2, 0, 2, 3) if sign > 0 else (0, 2, 1, 0, 3, 2)
    for i, (_, mk, bname, quad, ax) in enumerate(faces):
        packed, extra = normals[ax]
        for p in quad:
            u, v = tex_coord(p, ax)
            if world.compact:
                vbytes += struct.pack("<3f", *p) + color + struct.pack("<4f", u, v, lmap[0], lmap[1]) + packed
            else:
                vbytes += (struct.pack("<3f", *p) + extra[:4] + color + struct.pack("<4f", u, v, lmap[0], lmap[1]) +
                           packed + extra[4:])
        ibytes += struct.pack("<6H", *order)
        lo = tuple(min(p[k] for p in quad) for k in range(3))
        hi = tuple(max(p[k] for p in quad) for k in range(3))
        a = surfs + SURF * i
        src.wr(a + 0, "f", lo[0] - 1), src.wr(a + 4, "f", lo[1] - 1), src.wr(a + 8, "f", lo[2] - 1)
        src.wr(a + 12, "i", tsurf["layer"])
        src.wr(a + 16, "f", hi[0] + 1), src.wr(a + 20, "f", hi[1] + 1), src.wr(a + 24, "f", hi[2] + 1)
        src.wr(a + 28, "i", 4 * i)
        src.wr(a + 32, "H", 4)
        src.wr(a + 34, "H", 2)
        src.wr(a + 36, "i", 6 * i)
        half = math.sqrt(dot(vsub(hi, lo), vsub(hi, lo))) / 2
        src.wr(a + 40, "f", max(tsurf["himip"], half * half))
        src.wr(a + 44, "i", -1)
        target, kind_, slot = mats[mk]
        src.set_ptr(a + 48, target, kind_, slot)
        m, o = src.region(a + 52)
        m[o:o + 4] = surf_tail
        for k in range(3):
            src.wr(a + 56 + 4 * k, "f", lo[k])
            src.wr(a + 68 + 4 * k, "f", hi[k])
    rep("drawing: %d surfaces, %d vertices, %d indices" % (S, 4 * S, 6 * S))

    # ---- gfxworld
    w = gw
    src.wr(w + 16, "i", S)
    src.wr(w + 20, "i", 0), src.set_ptr(w + 24, 0), src.wr(w + 28, "i", 0), src.set_ptr(w + 32, 0)  # streaming
    src.wr(w + 36, "i", 0), src.set_ptr(w + 40, 0)  # sky surfaces
    src.wr(w + 500, "I", 4 * S)
    src.set_ptr(w + 504, src.put(bytes(vbytes), 16), K_INLINE)
    src.wr(w + 528, "i", 6 * S)
    src.set_ptr(w + 532, src.put(bytes(ibytes), 16), K_INLINE)
    lights = src.rd(w + 256, "I")
    sg = src.ptr(w + 828)
    for i in range(lights if sg else 0):  # shadow casters per light: none
        src.wr(sg + 12 * i, "H", 0), src.wr(sg + 12 * i + 2, "H", 0)
        src.set_ptr(sg + 12 * i + 4, 0), src.set_ptr(sg + 12 * i + 8, 0)
    bm, bm_count = src.ptr(w + 596), src.rd(w + 592, "i")
    for i in range(bm_count if bm else 0):
        b = bm + 60 * i
        if i == 0:
            src.wr(b + 52, "I", S), src.wr(b + 56, "I", 0)
            for k in range(3):
                src.wr(b + 28 + 4 * k, "f", rmin[k] - WALL), src.wr(b + 40 + 4 * k, "f", rmax[k] + WALL)
        else:
            src.wr(b + 52, "I", 0), src.wr(b + 56, "I", 0xFFFFFFFF)
    d = w + 836  # dpvs static
    smodels = src.rd(d, "I")
    if not keep_props:
        smodels = 0
        src.wr(d + 0, "I", 0), src.wr(d + 4, "I", 0), src.wr(d + 36, "I", 0)
        for off in (44, 48, 52, 68, 76, 84, 96):
            src.set_ptr(d + off, 0)
    src.wr(d + 8, "I", S)
    src.wr(d + 12, "I", 0), src.wr(d + 16, "I", S)
    for off in (20, 24, 28, 32):
        src.wr(d + off, "I", S)
    src.wr(d + 40, "I", (S + 127) // 128 * 4)
    src.set_ptr(d + 80, src.put(struct.pack("<%dH" % S, *range(S)), 16), K_INLINE)
    src.set_ptr(d + 88, surfs, K_INLINE)
    if not keep_props:  # dynamic props: none
        dd = w + 948
        for off in range(0, 16, 4):
            src.wr(dd + off, "I", 0)
        for off in range(16, 48, 4):
            src.set_ptr(dd + off, 0)
        for off in (804, 808, 816, 820, 824):
            src.set_ptr(w + off, 0)
    cells, ncells = src.ptr(w + 340), src.rd(w + 320, "i")
    for i in range(ncells if cells else 0):
        tree = src.alloc(40, 16)
        lo, hi = (rmin, rmax) if not smodels else (
            tuple(src.rd(w + 600 + 4 * k, "f") for k in range(3)), tuple(src.rd(w + 612 + 4 * k, "f") for k in range(3)))
        for k in range(3):
            src.wr(tree + 4 * k, "f", min(lo[k], rmin[k]) - WALL)
            src.wr(tree + 12 + 4 * k, "f", max(hi[k], rmax[k]) + WALL)
        src.wr(tree + 24, "H", 0), src.wr(tree + 26, "H", S), src.wr(tree + 28, "H", 0)
        if smodels:
            src.wr(tree + 30, "H", smodels)
            src.set_ptr(tree + 32, src.put(struct.pack("<%dH" % smodels, *range(smodels)), 4), K_INLINE)
        src.wr(cells + 56 * i + 24, "i", 1)
        src.set_ptr(cells + 56 * i + 28, tree, K_INLINE)
        src.wr(cells + 56 * i + 40, "i", 1)
        src.set_ptr(cells + 56 * i + 44, src.put(struct.pack("<i", 0), 4), K_INLINE)
    group = src.alloc(32, 16)
    for k in range(3):
        src.wr(group + 4 * k, "f", rmin[k] - WALL), src.wr(group + 12 + 4 * k, "f", rmax[k] + WALL)
    src.wr(group + 24, "i", S), src.wr(group + 28, "i", 0)
    src.wr(w + 260, "i", 1)
    src.set_ptr(d + 92, group, K_INLINE)
    rep("visibility: %d cells, each drawing every room surface%s" % (
        ncells, " and the map's %d static models" % smodels if smodels else ""))

    # ---- clipmap
    c = cm
    nb_old = src.rd(c + 148, "H")
    brushes_old = src.ptr(c + 152)
    tally = collections.Counter()
    for i in range(nb_old):
        b = brushes_old + BRUSH * i
        if src.rd(b + 28, "I") == 0 and src.rd(b + 12, "i") & 1:
            tally[src.read(b + 12, 4) + src.read(b + 36, 48) + src.read(b + 84, 4)] += 1
    if tally:
        tb = tally.most_common(1)[0][0]
        contents, flags, tverts = struct.unpack_from("<i", tb)[0], tb[4:52], struct.unpack_from("<I", tb, 52)[0]
    else:
        contents, flags, tverts = 1, struct.pack("<6i", *[1] * 6) + bytes(24), 0
    solid = boxes
    N = len(solid)
    if nb_old + N > 0xFFFF:
        raise zw.BuildError("too many brushes")
    with_verts = tverts > 0
    rep("collision: %d brushes, contents 0x%08x (the map's most common solid box brush)%s" % (
        N, contents & 0xFFFFFFFF, ", 8 corners each" if with_verts else ""))
    vstart = 0
    if with_verts:
        nv_old = src.rd(c + 88, "I")
        corners = b"".join(struct.pack("<3f", (mn, mx)[k & 1][0], (mn, mx)[(k >> 1) & 1][1], (mn, mx)[(k >> 2) & 1][2])
                           for _, mn, mx, _, _ in solid for k in range(8))
        verts = extend_array(src, c + 92, nv_old, 12, corners)
        src.wr(c + 88, "I", nv_old + 8 * N)
        vstart = verts + 12 * nv_old
    brushes = extend_array(src, c + 152, nb_old, BRUSH, bytes(BRUSH * N))
    for i, (_, mn, mx, _, _) in enumerate(solid):
        b = brushes + BRUSH * (nb_old + i)
        for k in range(3):
            src.wr(b + 4 * k, "f", mn[k]), src.wr(b + 16 + 4 * k, "f", mx[k])
        src.wr(b + 12, "i", contents)
        src.wr(b + 28, "I", 0)
        m, o = src.region(b + 36)
        m[o:o + 48] = flags
        if with_verts:
            src.wr(b + 84, "I", 8)
            src.set_ptr(b + 88, vstart + 12 * 8 * i, K_OFFSET)
    src.wr(c + 148, "H", nb_old + N)
    nn_old = src.rd(c + 56, "I")
    nodes = extend_array(src, c + 60, nn_old, NODE, bytes(NODE))
    node = nodes + NODE * nn_old
    src.wr(node + 0, "B", 0)
    src.wr(node + 2, "h", N)
    src.wr(node + 4, "i", contents)
    src.set_ptr(node + 8, src.put(struct.pack("<%dH" % N, *range(nb_old, nb_old + N)), 4), K_INLINE)
    src.wr(c + 56, "I", nn_old + 1)
    leafs, nleafs = src.ptr(c + 52), src.rd(c + 48, "I")

    def room_leaf(l, brush_node):
        src.wr(l + 0, "H", 0), src.wr(l + 2, "H", 0)
        src.wr(l + 4, "i", contents if brush_node else 0)
        src.wr(l + 8, "i", 0)
        for k in range(3):
            src.wr(l + 12 + 4 * k, "f", rmin[k] - 2 * WALL if brush_node else 0.0)
            src.wr(l + 24 + 4 * k, "f", rmax[k] + 2 * WALL if brush_node else 0.0)
        src.wr(l + 36, "i", brush_node)
    for i in range(nleafs):
        room_leaf(leafs + LEAF * i, nn_old)
    cmodels, ncm = src.ptr(c + 144), src.rd(c + 140, "I")
    for i in range(ncm if cmodels else 0):
        room_leaf(cmodels + 72 * i + 28, nn_old if i == 0 else 0)
    rep("collision: %d leafs point at the room's brush node (%d), %d brush models collide no more" % (
        nleafs, nn_old, max(ncm - 1, 0)))
    if not keep_props:
        src.wr(c + 16, "I", 0), src.set_ptr(c + 20, 0)  # static models
        for off in range(252, 262, 2):
            src.wr(c + off, "H", 0)
        for off in range(264, 312, 4):  # dynamic props
            src.set_ptr(c + off, 0)
        rep("props: the map's static models and dynamic props left out")

    # ---- zombie paths: the map's path nodes give way to nodes over the room's floor
    gws = next((h for t, h in assets if t == zw.ASSET_GAMEWORLD_SP), None)
    path_nodes = None
    if gws is None:
        rep("zombie paths: this zone has no path data (gameworld), so none written")
    else:
        old_n = src.rd(gws + 4, "i")
        props = paths.prop_obstacles(ents, (rmin, rmax))
        if props:
            rep("zombie paths: kept clear of %d of the map's models standing in the rooms (%.0f units round each)" % (
                len(props), paths.PROP_RADIUS))
        path_nodes, links, vis = paths.plan_nodes((rmin, rmax), boxes + props, spawn0)
        if not path_nodes:
            raise zw.BuildError("no room for zombie path nodes on the floor")
        cut = len(path_nodes) - len(paths.reachable(links))
        nl, vb, tr = paths.write(src, gws, path_nodes, links, vis)
        rep("zombie paths: %d nodes (the map's %d replaced), %d links, %d visibility bytes, %d tree records%s" % (
            len(path_nodes), old_n, nl, vb, tr, "" if not cut else "; WARNING: %d nodes cut off from node 0" % cut))
        if me and src.ptr(me + 4):
            text = src.string(src.ptr(me + 4)).decode("latin-1")
            text, dropped = paths.node_entities(text, path_nodes)
            raw = text.encode("latin-1")
            src.set_ptr(me + 4, src.put(raw, 1), K_INLINE)
            src.wr(me + 8, "i", len(raw))
            rep("entity string: the map's %d path node entities replaced by %d" % (dropped, len(path_nodes)))
            if zombies:
                grid = rooms and rooms != (1, 1)
                start_room = ((rmin[0], rmin[1]), (rmin[0] + ROOM_SIZE, rmin[1] + ROOM_SIZE) if grid else
                              (rmax[0], rmax[1]))
                text, counts, spots = paths.zombie_entities(text, path_nodes, start_room, spawns or [spawn0],
                                                            ROOM_SIZE)
                raw = text.encode("latin-1")
                src.set_ptr(me + 4, src.put(raw, 1), K_INLINE)
                src.wr(me + 8, "i", len(raw))
                rep("zombies: %d spawners and %d entrances moved onto %d path nodes %s; %d window pieces "
                    "(boards, clip, attack spots) taken out; %d zone volumes moved (the start zone's to the start "
                    "points)" % (counts["spawners"], counts["entrances"], len(spots),
                                 "outside the start room" if grid else "away from the start points",
                                 counts["window pieces"], counts["volumes"]))
                if not counts["spawners"] or not counts["entrances"]:
                    rep("  WARNING: the map has no zombie spawners or no entrances (exterior_goal structs)")

    # ---- write and read back
    t1 = time.time()
    report = {}
    new = zw.write_zone(src, zw.LIST, strings, report=report)
    rep("wrote %d bytes in %.0f s; pointers inline %d, inserted %d, offsets %d, aliases %d, unshared %d" % (
        len(new), time.time() - t1, report[K_INLINE], report[K_INSERT], report[K_OFFSET], report[K_ALIAS],
        report["unshared"]))
    if report["unshared"]:
        rep("  WARNING: %d references could not be shared and were written out again" % report["unshared"])
    z2, a2, _ = zw.read_zone(new, "built")
    g2, c2, _ = find_assets(a2)
    sp = zw.SrcSpace(z2)
    checks = [("surfaces", sp.rd(g2 + 16, "i"), S), ("vertices", sp.rd(g2 + 500, "I"), 4 * S),
              ("brushes", sp.rd(c2 + 148, "H"), nb_old + N), ("brush nodes", sp.rd(c2 + 56, "I"), nn_old + 1)]
    for what_, got, want in checks:
        if got != want:
            raise zw.BuildError("read back: %s %d, expected %d" % (what_, got, want))
    if path_nodes is not None:
        gws2 = next(h for t, h in a2 if t == zw.ASSET_GAMEWORLD_SP)
        n2, l2, v2, r2 = paths.read(sp, gws2)
        if len(n2) != len(path_nodes) or sum(len(v) for v in l2.values()) != nl or len(v2) != vb or len(r2) != tr:
            raise zw.BuildError("read back: the zombie paths differ from what was written")
        checks.append(("path nodes", len(n2), len(path_nodes)))
    v0 = struct.unpack_from("<3f", sp.read(sp.ptr(g2 + 504), 12))
    rep("read back with the repo's zone reader: every stream byte read; %s; first vertex %.0f %.0f %.0f" % (
        ", ".join("%s %d" % (a, b) for a, _, b in checks), *v0))
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zone", help="the map's converted zone (.ff), e.g. zombie_cod5_prototype.ff")
    ap.add_argument("--out", required=True, help="the new zone to write")
    ap.add_argument("--report", default="testroom_report.txt")
    ap.add_argument("--origin", nargs=3, type=float, metavar=("X", "Y", "Z"), help="build the room around this point")
    ap.add_argument("--map-textures", action="store_true", help="the map's floor material on every face")
    ap.add_argument("--keep-props", action="store_true", help="keep the map's static models and dynamic props")
    ap.add_argument("--rooms", metavar="COLSxROWS", help="a grid of rooms joined by doorways, e.g. 2x2 (step 3)")
    ap.add_argument("--zombies", action="store_true",
                    help="move the map's zombie spawners, entrances and zone volumes into the rooms (step 3)")
    args = ap.parse_args()
    rooms = None
    if args.rooms:
        m = re.match(r"^(\d+)x(\d+)$", args.rooms.lower())
        if not m or not (1 <= int(m.group(1)) <= 8 and 1 <= int(m.group(2)) <= 8):
            sys.exit("--rooms takes COLSxROWS, 1 to 8 each, e.g. 2x2")
        rooms = (int(m.group(1)), int(m.group(2)))
    if os.path.abspath(args.out) == os.path.abspath(args.zone):
        sys.exit("--out must be another file: the source zone is only read")
    rep = Report()
    with open(args.zone, "rb") as f:
        data = f.read()
    try:
        new = build(data, os.path.basename(args.zone), tuple(args.origin) if args.origin else None,
                    args.map_textures, args.keep_props, rep, rooms, args.zombies)
    except zw.BuildError as e:
        rep("FAILED: %s" % e)
        new = None
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(rep.lines) + "\n")
    if new is None:
        sys.exit(1)
    with open(args.out, "wb") as f:
        f.write(new)
    print("wrote %s and %s" % (args.out, args.report))


if __name__ == "__main__":
    main()
