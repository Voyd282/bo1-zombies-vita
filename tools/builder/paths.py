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
  bit i * (count - 1) + (j if j < i else j - 1). Nacht's node 0 row matches its links (1, 2, 4, 319, 320).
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
    n = len(vis)
    out = bytearray((n * (n - 1) + 7) // 8)
    for i, row in enumerate(vis):
        for j in row:
            k = i * (n - 1) + (j if j < i else j - 1)
            out[k >> 3] |= 1 << (k & 7)
    return bytes(out)


def vis_of(data, n, i, j):
    k = i * (n - 1) + (j if j < i else j - 1)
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
