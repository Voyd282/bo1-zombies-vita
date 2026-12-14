"""paths.py - zombie path data (the AI's path nodes) for a built map: planned from its solid boxes, written into the
map's gameworld in place of the map's own nodes.

Layout, from the zone loader (Load_PathData, Load_pathnode_t) and Nacht's path dump (path_dump.py):
  PathData (40 bytes, at +4 of the gameworld asset): node count, nodes (count + 128 records of 128 bytes, the last 128
  spare), base nodes (count + 128 of 16 bytes, runtime), chain node count, chain-for-node and node-for-chain (count
  u16 each), visibility bytes and bits, tree record count and records.
  A node's first 68 bytes: type (short, 1 = path node), spawn flags, five script strings (+6 to +14), origin (+20),
  angle (+32), forward x y (+36), radius (+44), use distance (+48), two overlap nodes (+52, -1), +60 -1, link count
  (+62, u16), links (+64). A link (12 bytes): distance (float), node (u16), then zeros. Links run in node order.
  Visibility: one bit for every ordered pair of different nodes, row by row (node i's row skips i itself):
  bit i * count + j (a full square, row by row, diagonal kept), found by scoring Nacht's bits (path_dump.py).
  Tree (16 bytes): axis (0 x, 1 y), split, then the two children (pointers into the tree: the first below the split,
  the second at or above it); a leaf has axis -1, then a node count and a pointer to the u16 node numbers.
"""
import math
import struct

import zw
from zw import K_INLINE, K_OFFSET

NODE, LINK, TREE = 128, 12, 16
SPARE = 128
SPACING = 128.0     # the node grid
CLEAR = 16.0        # how far a node or a link keeps from anything solid (a zombie is about 15 across the middle)
STEP_UP = 18.0      # lower than this is walked over
BODY = 72.0         # the height a zombie needs
EYE = 60.0          # visibility is tested at this height
LINK_MAX = 200.0    # the longest link (the grid's diagonal is 181)
LEAF_MAX = 4        # nodes in a tree leaf


def _hits(a, b, lo, hi):
    """does the 2D segment a-b touch the rectangle lo-hi (slab test)?"""
    t0, t1 = 0.0, 1.0
    for k in range(2):
        d = b[k] - a[k]
        if abs(d) < 1e-9:
            if a[k] < lo[k] or a[k] > hi[k]:
                return False
            continue
        u, v = (lo[k] - a[k]) / d, (hi[k] - a[k]) / d
        if u > v:
            u, v = v, u
        t0, t1 = max(t0, u), min(t1, v)
        if t0 > t1:
            return False
    return True


def _blocking(boxes, floor, z0, z1):
    """the 2D footprints of the boxes that fill any of the heights floor+z0 to floor+z1"""
    out = []
    for _, mn, mx, *_ in boxes:
        if mx[2] > floor + z0 and mn[2] < floor + z1:
            out.append(((mn[0], mn[1]), (mx[0], mx[1])))
    return out


def clear(a, b, rects, pad):
    for lo, hi in rects:
        if _hits(a, b, (lo[0] - pad, lo[1] - pad), (hi[0] + pad, hi[1] + pad)):
            return False
    return True


PROP_RADIUS = 48.0  # (the map's own models and brush models left in the rooms: kept clear of, by their origin)


def prop_obstacles(ents, bounds):
    """the map's script models and script brush models standing in the rooms (by origin; their size is not in the
    entity string), as boxes for the path planner only: Nacht's mobile generator, window boards and the like"""
    (x0, y0, floor), (x1, y1, _) = bounds
    R = PROP_RADIUS
    out = []
    for e in ents:
        c = e.get("classname", "")
        if c not in ("script_model", "script_brushmodel") or "origin" not in e:
            continue
        try:
            x, y, z = (float(v) for v in e["origin"].split())
        except ValueError:
            continue
        if (x, y, z) == (0.0, 0.0, 0.0):
            continue
        if x0 - R < x < x1 + R and y0 - R < y < y1 + R and floor - 96 < z < floor + BODY:
            out.append(("map %s %s" % (c, e.get("model", "")), (x - R, y - R, floor), (x + R, y + R, floor + BODY),
                        None, []))
    return out


def plan_nodes(bounds, boxes, start=None):
    """nodes [(x, y, z)], links {i: [(j, distance)]} and visibility rows (sets) for the rooms: a grid of nodes over the
    floor, one in every doorway (under each lintel), links between near nodes a zombie can walk between in a straight
    line, and visibility between nodes with a clear line at eye height"""
    (x0, y0, floor), (x1, y1, _) = bounds
    walk = _blocking(boxes, floor, STEP_UP, BODY)
    eye = _blocking(boxes, floor, EYE - 1, EYE + 1)
    pts = []
    nx, ny = int((x1 - x0) // SPACING), int((y1 - y0) // SPACING)
    for j in range(ny):
        for i in range(nx):
            p = (x0 + SPACING / 2 + i * SPACING, y0 + SPACING / 2 + j * SPACING)
            if clear(p, p, walk, CLEAR):
                pts.append(p)
    for name, mn, mx, *_ in boxes:
        if name.endswith(" lintel"):
            pts.append(((mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2))
    if start is not None:  # the start room's nodes first, so node 0 is near the players
        pts.sort(key=lambda p: (round(math.hypot(p[0] - start[0], p[1] - start[1]) / SPACING), p[1], p[0]))
    nodes = [(p[0], p[1], float(floor)) for p in pts]
    links = {i: [] for i in range(len(nodes))}
    vis = [set() for _ in nodes]
    for i, a in enumerate(pts):
        for j in range(i + 1, len(pts)):
            b = pts[j]
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d <= LINK_MAX and clear(a, b, walk, CLEAR):
                links[i].append((j, d))
                links[j].append((i, d))
            if clear(a, b, eye, 0.0):
                vis[i].add(j)
                vis[j].add(i)
    for i in links:
        links[i].sort()
    return nodes, links, vis


def reachable(links, first=0):
    seen, todo = {first}, [first]
    while todo:
        i = todo.pop()
        for j, _ in links[i]:
            if j not in seen:
                seen.add(j)
                todo.append(j)
    return seen


def vis_bits(vis):
    """a full square, row by row: bit i * count + j, the diagonal set (every node sees itself). Nacht's own bits
    read this way (its linked pairs 96%, pairs closer than 96 units 413 of 417, its diagonal 633 of 670). Nacht keeps
    only ceil(count * (count - 1) / 8) bytes, which cuts the last node's row short; these keep the whole square, so
    the game never reads past the end."""
    n = len(vis)
    out = bytearray((n * n + 7) // 8)
    for i, row in enumerate(vis):
        for j in set(row) | {i}:
            k = i * n + j
            out[k >> 3] |= 1 << (k & 7)
    return bytes(out)


def vis_of(data, n, i, j):
    k = i * n + j
    return (data[k >> 3] >> (k & 7)) & 1


def plan_tree(nodes):
    """the lookup tree, as records [(axis, split, (child, child)) or (-1, 0, [node numbers])], root first"""
    recs = []

    def split(ids):
        k = len(recs)
        recs.append(None)
        xs = [nodes[i][0] for i in ids]
        ys = [nodes[i][1] for i in ids]
        axis = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1
        vals = sorted(set(nodes[i][axis] for i in ids))
        if len(ids) <= LEAF_MAX or len(vals) < 2:
            recs[k] = (-1, 0.0, sorted(ids))
            return k
        cut = (vals[(len(vals) - 1) // 2] + vals[(len(vals) - 1) // 2 + 1]) / 2
        lo = [i for i in ids if nodes[i][axis] < cut]
        hi = [i for i in ids if nodes[i][axis] >= cut]
        a = split(lo)
        b = split(hi)
        recs[k] = (axis, cut, (a, b))
        return k
    split(list(range(len(nodes))))
    return recs


def find_tree(recs, nodes, p):
    """the leaf the point p falls in (as the engine walks the tree)"""
    k = 0
    while recs[k][0] >= 0:
        axis, cut, (a, b) = recs[k]
        k = b if p[axis] >= cut else a
    return recs[k][2]


def write(src, gws, nodes, links, vis):
    """replaces the path data at gws + 4 with these nodes; returns (links, visibility bytes, tree records)"""
    pd = gws + 4
    n = len(nodes)
    arr = src.alloc(NODE * (n + SPARE), 16)
    nl = 0
    for i, (x, y, z) in enumerate(nodes):
        a = arr + NODE * i
        src.wr(a + 0, "h", 1)
        src.wr(a + 20, "f", x), src.wr(a + 24, "f", y), src.wr(a + 28, "f", z)
        src.wr(a + 36, "f", 1.0)
        src.wr(a + 52, "h", -1), src.wr(a + 54, "h", -1)
        src.wr(a + 60, "h", -1)
        src.wr(a + 62, "H", len(links[i]))
        if links[i]:
            lk = b"".join(struct.pack("<fH6x", d, j) for j, d in links[i])
            src.set_ptr(a + 64, src.put(lk, 4), K_INLINE)
            nl += len(links[i])
    src.wr(pd + 0, "i", n)
    src.set_ptr(pd + 4, arr, K_INLINE)
    src.set_ptr(pd + 8, src.alloc(16 * (n + SPARE), 16), K_INLINE)
    src.wr(pd + 12, "i", 0)
    ident = struct.pack("<%dH" % n, *range(n))
    src.set_ptr(pd + 16, src.put(ident, 2), K_INLINE)
    src.set_ptr(pd + 20, src.put(ident, 2), K_INLINE)
    bits = vis_bits(vis)
    src.wr(pd + 24, "i", len(bits))
    src.set_ptr(pd + 28, src.put(bits, 1), K_INLINE)
    recs = plan_tree(nodes)
    tree = src.alloc(TREE * len(recs), 16)
    for k, (axis, cut, info) in enumerate(recs):
        t = tree + TREE * k
        src.wr(t, "i", axis)
        src.wr(t + 4, "f", cut)
        if axis < 0:
            src.wr(t + 8, "i", len(info))
            src.set_ptr(t + 12, src.put(struct.pack("<%dH" % len(info), *info), 2), K_INLINE)
        else:
            src.set_ptr(t + 8, tree + TREE * info[0], K_OFFSET)
            src.set_ptr(t + 12, tree + TREE * info[1], K_OFFSET)
    src.wr(pd + 32, "i", len(recs))
    src.set_ptr(pd + 36, tree, K_INLINE)
    return nl, len(bits), len(recs)


def read(sp, gws):
    """(nodes, links {i: [(j, d)]}, visibility bytes, tree records) of a zone's path data, for checks"""
    pd = gws + 4
    n = sp.rd(pd, "i")
    arr = sp.ptr(pd + 4)
    nodes, links = [], {}
    for i in range(n):
        a = arr + NODE * i
        nodes.append(struct.unpack("<3f", sp.read(a + 20, 12)))
        c = sp.rd(a + 62, "H")
        lp = sp.ptr(a + 64)
        links[i] = [(struct.unpack("<fH", sp.read(lp + LINK * k, 6))[::-1]) for k in range(c)] if c else []
    vis = sp.read(sp.ptr(pd + 28), sp.rd(pd + 24, "i"))
    tree, tc = sp.ptr(pd + 36), sp.rd(pd + 32, "i")
    recs = []
    for k in range(tc):
        t = tree + TREE * k
        axis, cut = sp.rd(t, "i"), sp.rd(t + 4, "f")
        if axis < 0:
            c = sp.rd(t + 8, "i")
            recs.append((axis, cut, list(struct.unpack("<%dH" % c, sp.read(sp.ptr(t + 12), 2 * c)))))
        else:
            recs.append((axis, cut, ((sp.ptr(t + 8) - tree) // TREE, (sp.ptr(t + 12) - tree) // TREE)))
    return nodes, links, vis, recs


def node_entities(text, nodes):
    """the entity string with the map's path node entities taken out and these nodes put in, in node order"""
    import re
    end = "\0" if text.endswith("\0") else ""
    body = text.rstrip("\0")
    kept, dropped = [], 0
    pos = 0
    for m in re.finditer(r"\{[^{}]*\}\n?", body):
        block = m.group(0)
        kept.append(body[pos:m.start()])
        if re.search(r'"classname"\s+"node_', block):
            dropped += 1
        else:
            kept.append(block)
        pos = m.end()
    kept.append(body[pos:])
    out = "".join(kept)
    if out and not out.endswith("\n"):
        out += "\n"
    out += "".join('{\n"origin" "%g %g %g"\n"classname" "node_pathnode"\n}\n' % p for p in nodes)
    return out + end, dropped


# ---- step 3, part 3: the map's zombie spawners, entrances and zone volumes moved into the rooms (--zombies)
#
# Retail zombies (maps\_zombiemode_spawner) walk from their spawner to one of the 3 closest "exterior_goal" structs
# (a window), tear its boards down, then hunt the players. An exterior_goal with no target, or with script_noteworthy
# "no_blocker", has no boards to tear, so the zombie goes straight on to the players: the rooms use the map's own
# entrances that way, moved onto path nodes in the rooms. The windows' own pieces (boards, clip, attack spots: the
# entities named by each entrance's target) are taken out with them. Spawners belong to a zone by their targetname and
# spawn only while a player stands in one of that zone's volumes (info_volume): the start zone's volumes go to the
# start points, the other zones' to the other rooms.

ZONE_Z = 56.0     # a moved zone volume's origin above the floor (Nacht's ground-floor volumes sit about 55 above it)
ZONE_START = "start_zone"


def _blocks(text):
    import re
    body = text.rstrip("\0")
    out, pos = [], 0
    for m in re.finditer(r"\{([^{}]*)\}\n?", body):
        out.append(("raw", body[pos:m.start()]))
        out.append(("ent", re.findall(r'"([^"]*)"\s+"([^"]*)"', m.group(1))))
        pos = m.end()
    out.append(("raw", body[pos:]))
    return out


def _get(kv, key):
    return next((v for k, v in kv if k == key), None)


def _set(kv, key, value):
    """kv with key set (or taken out when value is None), order kept"""
    out, done = [], False
    for k, v in kv:
        if k == key:
            if value is not None and not done:
                out.append((k, value))
            done = True
        else:
            out.append((k, v))
    if not done and value is not None:
        out.append((key, value))
    return out


def zombie_entities(text, nodes, start_room, spawns, room_size):
    """the entity string with the zombie spawners, entrances and zone volumes moved into the rooms;
    returns (text, counts {spawners, entrances, window pieces, volumes}, spawn spots)"""
    end = "\0" if text.endswith("\0") else ""
    blocks = _blocks(text)
    floor = min(n[2] for n in nodes)
    (sx0, sy0), (sx1, sy1) = start_room
    s0 = min(spawns, key=lambda p: p[2])

    def in_start(p):
        return sx0 <= p[0] <= sx1 and sy0 <= p[1] <= sy1
    far = [n for n in nodes if not in_start(n)]
    if not far:  # (one room: the half of the nodes farthest from the start points)
        far = sorted(nodes, key=lambda n: -math.dist(n[:2], s0[:2]))[:max(1, len(nodes) // 2)]
    far.sort(key=lambda n: (math.atan2(n[1] - s0[1], n[0] - s0[0]), -math.dist(n[:2], s0[:2])))
    # spread the spots: every 7th node round the start, so neighbours in the list are not neighbours on the floor
    step = 7 if len(far) % 7 else 5
    spots = [far[(k * step) % len(far)] for k in range(len(far))] if len(far) > 1 else far

    ents = [kv for kind, kv in blocks if kind == "ent"]
    windows = {_get(kv, "target") for kv in ents
               if _get(kv, "classname") == "script_struct" and _get(kv, "targetname") == "exterior_goal"} - {None}
    zones = []
    for kv in ents:
        if _get(kv, "classname") == "info_volume" and _get(kv, "targetname") and _get(kv, "targetname") not in zones:
            zones.append(_get(kv, "targetname"))
    start_zone = ZONE_START if ZONE_START in zones else (zones[0] if zones else None)
    # the other rooms' centres, for the other zones' volumes
    centres = []
    for n in far:
        c = (sx0 + room_size / 2 + room_size * round((n[0] - sx0 - room_size / 2) / room_size),
             sy0 + room_size / 2 + room_size * round((n[1] - sy0 - room_size / 2) / room_size))
        if c not in centres and not in_start(c):
            centres.append(c)
    counts = {"spawners": 0, "entrances": 0, "window pieces": 0, "volumes": 0}
    k_sp = k_go = k_st = 0
    out = []
    for kind, kv in blocks:
        if kind == "raw":
            out.append(kv)
            continue
        cls, tn = _get(kv, "classname") or "", _get(kv, "targetname")
        if tn in windows and not (cls == "script_struct" and tn == "exterior_goal"):
            counts["window pieces"] += 1
            continue
        if cls.startswith("actor_zombie") or (cls.startswith("actor_") and _get(kv, "script_noteworthy") == "zombie_spawner"):
            p = spots[(k_sp * 3) % len(spots)]
            k_sp += 1
            kv = _set(_set(kv, "origin", "%g %g %g" % (p[0], p[1], p[2] + 1)), "target", None)
            counts["spawners"] += 1
        elif cls == "script_struct" and tn == "exterior_goal":
            p = spots[(k_go * 3 + 1) % len(spots)]
            k_go += 1
            kv = _set(_set(_set(kv, "origin", "%g %g %g" % (p[0], p[1], p[2])), "target", None),
                      "script_noteworthy", "no_blocker")
            counts["entrances"] += 1
        elif cls == "info_volume" and tn in zones:
            if tn == start_zone or not centres:
                p = spawns[k_st % len(spawns)]
                k_st += 1
            else:
                p = centres[(zones.index(tn) - 1) % len(centres)]
            kv = _set(kv, "origin", "%g %g %g" % (p[0], p[1], floor + ZONE_Z))
            counts["volumes"] += 1
        out.append("{\n" + "".join('"%s" "%s"\n' % (k, v) for k, v in kv) + "}\n")
    return "".join(out) + end, counts, spots
