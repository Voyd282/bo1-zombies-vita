"""coll_dump.py - how a converted map stores its triangle collision (terrain and meshes), for writing Town's collision.

    py -3 -I tools\\builder\\coll_dump.py C:\\path\\to\\bo1zombies\\zone\\zombie_cod5_prototype.ff --out coll_dump.txt

Read only: nothing is changed. Brushes (boxes and other convex shapes) are what the test rooms use; a real map like
Town is mostly triangles, which the clip map keeps in separate arrays: vertices, triangle indices, walkable-edge bits,
borders, partitions (small groups of triangles) and an AABB tree over them, reached from the leafs and brush models.
This writes their counts, the first records of each word by word, and checks of how they point at each other, so the
builder can write the same for Town. Only numbers from your own converted zone go into the file.
"""
import argparse
import collections
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zw  # noqa: E402
from path_dump import word_line  # noqa: E402

# clipMap_t fields (Load_clipMap_t): count, pointer
FIELDS = [("leafs (44 B)", 48, 52, 44), ("vertices (vec3)", 80, 84, 12), ("shared vec3", 88, 92, 12),
          ("ushort list (+96/+100)", 96, 100, 2), ("borders (28 B)", 116, 120, 28),
          ("partitions (20 B)", 124, 128, 20), ("aabb trees (32 B)", 132, 136, 32), ("cmodels (72 B)", 140, 144, 72)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zone")
    ap.add_argument("--out", default="coll_dump.txt")
    ap.add_argument("--records", type=int, default=8, help="records of each array written word by word (default 8)")
    args = ap.parse_args()
    zone, assets, strings = zw.read_zone_file(args.zone)
    src = zw.SrcSpace(zone, strings)
    L = ["coll_dump.py: %s, %d assets" % (os.path.basename(args.zone), len(assets))]
    cms = [h for t, h in assets if t in (zw.ASSET_CLIPMAP, zw.ASSET_CLIPMAP_PVS)]
    if not cms:
        L.append("no clip map in this zone")
    for cm in cms[:1]:
        cnt = {}
        ptr = {}
        for name, c, p, size in FIELDS:
            cnt[name], ptr[name] = src.rd(cm + c, "I"), src.ptr(cm + p)
        ntri = src.rd(cm + 104, "i")
        tri_p, walk_p = src.ptr(cm + 108), src.ptr(cm + 112)
        L.append("== counts: " + ", ".join("%s %d" % (n, cnt[n]) for n, *_ in FIELDS) +
                 ", triangles %d (indices %d), walkable bytes %d" % (ntri, 3 * ntri, 4 * ((3 * ntri + 31) >> 5)))
        L.append("== clip map header words +0..+180 (the counts and pointers above, and what sits between):")
        L += word_line(src.read(cm, 184))

        verts = [struct.unpack_from("<3f", src.read(ptr["vertices (vec3)"] + 12 * i, 12)) for i in
                 range(cnt["vertices (vec3)"])] if ptr["vertices (vec3)"] else []
        tris = struct.unpack("<%dH" % (3 * ntri), src.read(tri_p, 6 * ntri)) if tri_p and ntri else ()
        ul = struct.unpack("<%dH" % cnt["ushort list (+96/+100)"],
                           src.read(ptr["ushort list (+96/+100)"], 2 * cnt["ushort list (+96/+100)"])) \
            if ptr["ushort list (+96/+100)"] else ()
        L.append("== triangle indices: max %d (vertices %d, shared vec3 %d); first 12 triangles: %s" % (
            max(tris) if tris else -1, cnt["vertices (vec3)"], cnt["shared vec3"],
            " ".join("(%d %d %d)" % tris[3 * i:3 * i + 3] for i in range(min(12, ntri)))))
        L.append("== ushort list: max %d; first 48: %s" % (max(ul) if ul else -1, " ".join(map(str, ul[:48]))))
        if walk_p:
            wb = src.read(walk_p, 4 * ((3 * ntri + 31) >> 5))
            ones = sum(bin(b).count("1") for b in wb)
            L.append("== walkable-edge bits: %d set of %d (3 a triangle); first 32 bytes %s" % (
                ones, 3 * ntri, wb[:32].hex()))
        for name, c, p, size in FIELDS:
            if not ptr[name] or name.startswith("vertices") or name.startswith("ushort"):
                continue
            L.append("== %s: %d records, first %d word by word" % (name, cnt[name], args.records))
            for k in range(min(args.records, cnt[name])):
                L.append("  [%d]" % k)
                L += word_line(src.read(ptr[name] + size * k, size))
        L.append("== first 16 vertices: " + "; ".join("%.1f %.1f %.1f" % v for v in verts[:16]))

        # ---- partitions: which words are first triangle, triangle count, vertex list start and count?
        P, np_ = ptr["partitions (20 B)"], cnt["partitions (20 B)"]
        parts = [src.read(P + 20 * k, 20) for k in range(np_)] if P else []
        bp = ptr["borders (28 B)"]
        L.append("== partitions, every one (bytes 0-3, then words +4 +8 +12, then the border pointer as a border "
                 "number):")
        stats = collections.Counter()
        prev = None
        for k, rec in enumerate(parts):
            b0, b1, b2, b3 = rec[:4]
            w4, w8, w12 = struct.unpack_from("<3i", rec, 4)
            bptr = src.ptr(P + 20 * k + 16)
            bn = (bptr - bp) / 28 if bptr and bp else -1
            if k < 200:
                L.append("  [%d] bytes %d %d %d %d  +4 %d  +8 %d  +12 %d  borders at %s" % (
                    k, b0, b1, b2, b3, w4, w8, w12, bn))
            if prev is not None:
                stats["+4 = previous +4 + previous byte 0"] += (w4 == prev[1] + prev[0][0])
                stats["+12 = previous +12 + previous +8"] += (w12 == prev[3] + prev[2])
                stats["border number = previous + previous byte 1"] += (bn == prev[4] + prev[0][1])
            prev = (rec, w4, w8, w12, bn)
        if parts:
            last = parts[-1]
            lw4, lw8, lw12 = struct.unpack_from("<3i", last, 4)
            L.append("== partition checks over %d (each should be %d if the guess is right): %s" % (
                np_, np_ - 1, "; ".join("%s %d" % kv for kv in stats.items())))
            L.append("   last +4 + byte 0 = %d (triangles %d); last +12 + +8 = %d (ushort list %d); sum of byte 1 = %d "
                     "(borders %d); sum of +8 = %d" % (lw4 + last[0], ntri, lw12 + lw8, cnt["ushort list (+96/+100)"],
                                                      sum(r[1] for r in parts), cnt["borders (28 B)"],
                                                      sum(struct.unpack_from("<i", r, 8)[0] for r in parts)))
            # do a partition's triangles use only the vertices of its list?
            ok = tot = 0
            for k, rec in enumerate(parts[:2000]):
                w4, w8, w12 = struct.unpack_from("<3i", rec, 4)
                vs = set(ul[w12:w12 + w8])
                used = set(tris[3 * w4:3 * (w4 + rec[0])])
                tot += 1
                ok += used <= vs
            L.append("   partitions whose triangles use only the vertices of their own list: %d of %d" % (ok, tot))

        # ---- aabb trees: origin, material/child count, half size, then child or partition index
        T, nt = ptr["aabb trees (32 B)"], cnt["aabb trees (32 B)"]
        if T:
            leaf_ok = leaf_n = inner_ok = inner_n = cover_ok = cover_n = 0
            for k in range(nt):
                rec = src.read(T + 32 * k, 32)
                o = struct.unpack_from("<3f", rec, 0)
                mat, ch = struct.unpack_from("<2H", rec, 12)
                h = struct.unpack_from("<3f", rec, 16)
                u = struct.unpack_from("<i", rec, 28)[0]
                if ch == 0:
                    leaf_n += 1
                    leaf_ok += 0 <= u < np_
                    if 0 <= u < np_ and cover_n < 3000:
                        rec_p = parts[u]
                        w4 = struct.unpack_from("<i", rec_p, 4)[0]
                        idx = tris[3 * w4:3 * (w4 + rec_p[0])]
                        cover_n += 1
                        cover_ok += all(all(abs(verts[i][a] - o[a]) <= h[a] + 0.6 for a in range(3)) for i in idx
                                        if i < len(verts))
                else:
                    inner_n += 1
                    inner_ok += 0 < u and u + ch <= nt
            L.append("== aabb tree checks: leaf records (child count 0) %d, pointing at a partition %d; inner records %d, "
                     "children inside the array %d; leaf boxes holding their partition's triangles %d of %d" % (
                         leaf_n, leaf_ok, inner_n, inner_ok, cover_ok, cover_n))
        # ---- leafs: which point at aabb trees?
        LF, nl = ptr["leafs (44 B)"], cnt["leafs (44 B)"]
        if LF:
            with_aabb = 0
            for k in range(nl):
                first, n = struct.unpack_from("<2H", src.read(LF + 44 * k, 4))
                with_aabb += n > 0
            L.append("== leafs with aabb trees (+0 first, +2 count): %d of %d" % (with_aabb, nl))
            shown = 0
            for k in range(nl):
                rec = src.read(LF + 44 * k, 44)
                if struct.unpack_from("<H", rec, 2)[0] and shown < 6:
                    L.append("  leaf [%d]" % k)
                    L += word_line(rec)
                    shown += 1
        CM, nc = ptr["cmodels (72 B)"], cnt["cmodels (72 B)"]
        if CM:
            L.append("== cmodel [0] (the world) and [1] word by word:")
            for k in range(min(2, nc)):
                L.append("  [%d]" % k)
                L += word_line(src.read(CM + 72 * k, 72))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("wrote %s (%d lines)" % (args.out, len(L)))


if __name__ == "__main__":
    main()
