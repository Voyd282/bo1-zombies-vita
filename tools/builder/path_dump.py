"""path_dump.py - how a converted map stores its zombie paths and spawners, for writing paths into built maps.

    py -3 -I tools\\builder\\path_dump.py C:\\path\\to\\bo1zombies\\zone\\zombie_cod5_prototype.ff --out path_dump.txt

Read only: nothing is changed. It writes:
  - the path data header (node count, chain arrays, node-to-node visibility size, the lookup tree);
  - the first nodes word by word (128 bytes each), with their script strings and their links (12 bytes each);
  - every node in one line (type, origin, link count) and every node entity of the entity string in the same order,
    so the two can be matched up;
  - the first records of the other arrays (base nodes, chain arrays, visibility bytes, lookup tree);
  - how many entities of each class the map has, and every entity that is not a path node or a light, whole
    (zombie spawners, spawn points, zone volumes, doors, triggers, structs).
Only numbers and names from your own converted zone go into the file.
"""
import argparse
import collections
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zw  # noqa: E402

NODE, LINK, BASE, TREE = 128, 12, 16, 16
STRINGS = (6, 8, 10, 12, 14)  # (the script strings of pathnode_constant_t: Load_pathnode_constant_t)


def word_line(data):
    out = []
    for o in range(0, len(data) - len(data) % 4, 4):
        u = struct.unpack_from("<I", data, o)[0]
        i = struct.unpack_from("<i", data, o)[0]
        f = struct.unpack_from("<f", data, o)[0]
        h = struct.unpack_from("<2H", data, o)
        fs = ("%.6g" % f) if 1e-4 < abs(f) < 1e7 else ""
        out.append("    +%-3d 0x%08x %11d  halves %5d %5d  %s" % (o, u, i, h[0], h[1], fs))
    return out


def parse_entities(text):
    ents, cur = [], None
    for line in text.split("\n"):
        line = line.strip()
        if line == "{":
            cur = []
        elif line == "}" and cur is not None:
            ents.append(cur)
            cur = None
        elif cur is not None and line.startswith('"'):
            parts = line.split('"')
            if len(parts) >= 4:
                cur.append((parts[1], parts[3]))
    return ents


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zone")
    ap.add_argument("--out", default="path_dump.txt")
    ap.add_argument("--nodes", type=int, default=24, help="nodes written word by word (default 24)")
    args = ap.parse_args()
    zone, assets, strings = zw.read_zone_file(args.zone)
    src = zw.SrcSpace(zone, strings)
    lines = ["path_dump.py: %s, %d assets" % (os.path.basename(args.zone), len(assets))]

    gws = [h for t, h in assets if t == zw.ASSET_GAMEWORLD_SP]
    if not gws:
        lines.append("no gameworld_sp asset in this zone")
    for gw in gws:
        pd = gw + 4
        count = src.rd(pd, "I")
        nodes, bases = src.ptr(pd + 4), src.ptr(pd + 8)
        chains = src.rd(pd + 12, "I")
        c4n, n4c = src.ptr(pd + 16), src.ptr(pd + 20)
        vis_bytes, vis = src.rd(pd + 24, "i"), src.ptr(pd + 28)
        tree_count, tree = src.rd(pd + 32, "i"), src.ptr(pd + 36)
        lines.append("== path data: %d nodes (+128 spare), chain nodes %d, visibility %d bytes, lookup tree %d records"
                     % (count, chains, vis_bytes, tree_count))
        lines.append("   pointers: nodes 0x%08x, base nodes 0x%08x, chain-for-node 0x%08x, node-for-chain 0x%08x, "
                     "visibility 0x%08x, tree 0x%08x" % (nodes, bases, c4n, n4c, vis, tree))

        def strs(n):
            out = []
            for o in STRINGS:
                try:
                    s = src.script_string(n + o)
                except Exception:
                    s = "?"
                out.append("+%d=%s" % (o, s if s else "-"))
            return " ".join(out)

        lines.append("== every node: index, type (+0 short), spawnflags (+2), origin (+20), angle (+32), radius (+44), "
                     "links (+62), strings")
        for k in range(count):
            n = nodes + NODE * k
            o = struct.unpack("<3f", src.read(n + 20, 12))
            lines.append("  [%d] type %d flags %d origin %.1f %.1f %.1f angle %.1f radius %.1f links %d  %s" % (
                k, src.rd(n, "H"), src.rd(n + 2, "H"), o[0], o[1], o[2], src.rd(n + 32, "f"), src.rd(n + 44, "f"),
                src.rd(n + 62, "H"), strs(n)))
        for k in range(min(args.nodes, count)):
            n = nodes + NODE * k
            lines.append("== node %d word by word (%s)" % (k, strs(n)))
            lines += word_line(src.read(n, NODE))
            nl, lp = src.rd(n + 62, "H"), src.ptr(n + 64)
            if nl and lp:
                lines.append("   links (%d at 0x%08x):" % (nl, lp))
                for j in range(nl):
                    rec = src.read(lp + LINK * j, LINK)
                    f0, = struct.unpack_from("<f", rec, 0)
                    h = struct.unpack_from("<4H", rec, 4)
                    lines.append("     [%d] +0 %.2f (float)  +4 halves %d %d %d %d  bytes %s" % (
                        j, f0, h[0], h[1], h[2], h[3], rec.hex()))
        if bases:
            lines.append("== base nodes (first %d of %d, 16 bytes):" % (args.nodes, count + 128))
            for k in range(min(args.nodes, count)):
                lines.append("  [%d] %s" % (k, src.read(bases + BASE * k, BASE).hex()))
        for name, p in (("chain-for-node", c4n), ("node-for-chain", n4c)):
            if p:
                vals = struct.unpack("<%dH" % min(count, 64), src.read(p, 2 * min(count, 64)))
                lines.append("== %s (first %d): %s" % (name, len(vals), " ".join(map(str, vals))))
        if vis and vis_bytes > 0:
            lines.append("== visibility: first 64 of %d bytes: %s" % (vis_bytes, src.read(vis, min(64, vis_bytes)).hex()))
            ones = sum(bin(b).count("1") for b in src.read(vis, vis_bytes))
            lines.append("   %d bits set of %d (count^2 = %d, count*(count-1)/2 = %d)" % (
                ones, 8 * vis_bytes, count * count, count * (count - 1) // 2))
            # which layout? every candidate is scored: nodes joined by a link stand next to each other, so in the right
            # layout nearly all of them see each other, and the bits agree both ways. A wrong layout scores near the
            # share of bits set.
            vb = src.read(vis, vis_bytes)
            half = count * (count - 1) // 2
            nbits = 8 * len(vb)

            def tri(i, j):  # unordered pair, lower triangle (bigger index first)
                if i < j:
                    i, j = j, i
                return i * (i - 1) // 2 + j

            def tri_up(i, j):  # unordered pair, upper triangle by rows
                if i > j:
                    i, j = j, i
                return i * (2 * count - i - 1) // 2 + (j - i - 1)
            layouts = [
                ("ordered pairs, row i skips i", lambda i, j: i * (count - 1) + (j if j < i else j - 1)),
                ("ordered pairs, column j skips j", lambda i, j: j * (count - 1) + (i if i < j else i - 1)),
                ("full square, row by row (diagonal kept; the builder's)", lambda i, j: i * count + j),
                ("lower triangle, 2 bits a pair, first bit", lambda i, j: 2 * tri(i, j)),
                ("lower triangle, 2 bits a pair, second bit", lambda i, j: 2 * tri(i, j) + 1),
                ("upper triangle, 2 bits a pair, first bit", lambda i, j: 2 * tri_up(i, j)),
                ("upper triangle, 2 bits a pair, second bit", lambda i, j: 2 * tri_up(i, j) + 1),
                ("lower triangle, first half-table", lambda i, j: tri(i, j)),
                ("lower triangle, second half-table", lambda i, j: half + tri(i, j)),
                ("upper triangle, first half-table", lambda i, j: tri_up(i, j)),
                ("upper triangle, second half-table", lambda i, j: half + tri_up(i, j)),
                ("lower triangle, half-table by smaller index first", lambda i, j: tri(i, j) + (half if i < j else 0)),
            ]
            pairs = []
            for i in range(count):
                n = nodes + NODE * i
                lp = src.ptr(n + 64)
                for j in range(src.rd(n + 62, "H") if lp else 0):
                    t = src.rd(lp + LINK * j + 4, "H")
                    if t < count and t != i:
                        pairs.append((i, t))
            pos = [struct.unpack("<3f", src.read(nodes + NODE * k + 20, 12)) for k in range(count)]
            near = [(i, j) for i in range(count) for j in range(i + 1, count)
                    if 0 < math.dist(pos[i], pos[j]) < 96]
            lines.append("   bits set: %.1f%% of all bits" % (100.0 * ones / max(1, nbits)))
            lines.append("   layout check (score each way of reading the bits; the right one should see nearly every "
                         "linked pair and %d pairs closer than 96 units):" % len(near))
            for label, f in layouts:
                def bit(i, j):
                    k = f(i, j)
                    return (vb[k >> 3] >> (k & 7)) & 1 if 0 <= k < nbits else 0
                seen = sum(bit(i, j) for i, j in pairs)
                close = sum(bit(i, j) for i, j in near)
                same = sum(bit(i, j) == bit(j, i) for i in range(0, count, 3) for j in range(i + 1, count, 2))
                tot = sum(1 for i in range(0, count, 3) for j in range(i + 1, count, 2))
                lines.append("     %-50s linked %d of %d (%.1f%%), close %d of %d, agree both ways %.1f%%" % (
                    label, seen, len(pairs), 100.0 * seen / max(1, len(pairs)), close, len(near),
                    100.0 * same / max(1, tot)))
            raw = os.path.splitext(args.out)[0] + "_vis.bin"
            with open(raw, "wb") as f:
                f.write(vb)
            lines.append("   the visibility bytes are also written whole to %s" % os.path.basename(raw))
        if tree:
            lines.append("== lookup tree (first 40 of %d, 16 bytes: axis, split, then two children or a node list):"
                         % tree_count)
            for k in range(min(40, tree_count)):
                t = tree + TREE * k
                axis, dist = src.rd(t, "i"), src.rd(t + 4, "f")
                if axis < 0:
                    c, p = src.rd(t + 8, "i"), src.ptr(t + 12)
                    ids = struct.unpack("<%dH" % min(c, 16), src.read(p, 2 * min(c, 16))) if p and c > 0 else ()
                    lines.append("  [%d] axis %d dist %.1f: %d nodes %s" % (k, axis, dist, c, list(ids)))
                else:
                    a, b = src.ptr(t + 8), src.ptr(t + 12)
                    lines.append("  [%d] axis %d dist %.1f: children %s %s" % (
                        k, axis, dist, "-" if not a else (a - tree) / TREE, "-" if not b else (b - tree) / TREE))

    ment = [h for t, h in assets if t == zw.ASSET_MAPENTS]
    if not ment:  # (the converted maps keep their entities inside the clip map: clipMap_t + 172)
        ment = [src.ptr(h + 172) for t, h in assets if t in (zw.ASSET_CLIPMAP, zw.ASSET_CLIPMAP_PVS) and src.ptr(h + 172)]
    if not ment:
        lines.append("== no entity string found")
    for h in ment[:1]:
        text = src.string(src.ptr(h + 4)).decode("latin-1").rstrip("\0")
        ents = parse_entities(text)
        classes = collections.Counter(dict(e).get("classname", "?") for e in ents)
        lines.append("== entities: %d" % len(ents))
        for c, n in classes.most_common():
            lines.append("  %5d %s" % (n, c))
        lines.append("== node entities in order (to match the nodes above):")
        k = 0
        for e in ents:
            d = dict(e)
            if d.get("classname", "").startswith("node_"):
                lines.append("  [%d] %s origin %s angles %s targetname %s target %s" % (
                    k, d["classname"], d.get("origin", "-"), d.get("angles", "-"), d.get("targetname", "-"),
                    d.get("target", "-")))
                k += 1
        lines.append("== every other entity but lights, whole:")
        for e in ents:
            c = dict(e).get("classname", "")
            if c.startswith("node_") or c.startswith("light") or c == "worldspawn":
                continue
            lines.append("  { " + " | ".join('%s=%s' % kv for kv in e) + " }")
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote %s (%d lines)" % (args.out, len(lines)))


if __name__ == "__main__":
    main()
