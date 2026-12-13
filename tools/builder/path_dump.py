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
            # which layout? one bit per ordered pair (row i skips i): linked nodes must see each other
            vb = src.read(vis, vis_bytes)

            def bit(i, j):
                k = i * (count - 1) + (j if j < i else j - 1)
                return (vb[k >> 3] >> (k & 7)) & 1 if (k >> 3) < len(vb) else 0
            linked = seen = 0
            for i in range(count):
                n = nodes + NODE * i
                lp = src.ptr(n + 64)
                for j in range(src.rd(n + 62, "H") if lp else 0):
                    t = src.rd(lp + LINK * j + 4, "H")
                    if t < count and t != i:
                        linked += 1
                        seen += bit(i, t)
            same = sum(bit(i, j) == bit(j, i) for i in range(count) for j in range(i + 1, count))
            lines.append("   layout check (one bit per ordered pair, row by row): linked pairs that see each other "
                         "%d of %d; pairs that agree both ways %d of %d" % (seen, linked, same,
                                                                            count * (count - 1) // 2))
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
