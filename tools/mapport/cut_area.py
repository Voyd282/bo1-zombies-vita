"""cut_area.py - step 2 of the map port: look at a whole-map export and cut one area out of it.

    python cut_area.py survey <export.obj> <out dir> [--up z|y]
    python cut_area.py crop   <export.obj> <out dir> --box X0 Y0 X1 Y1 [--zmin Z] [--zmax Z] [--up z|y]
                              [--models <husky .map>]

survey: writes survey.png (the whole export from above, coloured by height, with a labelled grid in game units) and
survey.txt (the export's size and bounds, and which axis looks like "up"). Use the picture to find the area you want
(for TranZit: Town) and read its box off the grid.

crop: keeps the triangles whose centre is inside the box (x0..x1, y0..y1, optionally zmin..zmax), and writes
  area.obj / area.mtl   the cut-out area (the MTL's texture paths made absolute, so step 3 finds the textures)
  area_models.txt       the static models (props) of the Husky .map inside the box, one per line, if --models
  area.png              the area from above
  report.txt            what step 3 and the Vita need to know: triangles, vertices, materials, textures found,
                        props, and a rough size estimate against the Vita converter's custom-map budget
Send report.txt (a small text file, no game data in it) when you want help with the next step.

Everything this writes is made from your own game export and stays on your PC: don't share it.
Needs Python 3.8+ with numpy and Pillow (pip install numpy pillow).
"""
import argparse
import collections
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objmesh  # noqa: E402

# the Vita converter's limits for a custom map (converter/convert_all.py): MAP_BUDGET, BIG_MAP_POOL, GPU_BUDGET
MAP_BUDGET_MB, BIG_MAP_MB, GPU_BUDGET_MB = 76.0, 91.0, 24.0
# rough bytes per item in a compiled Black Ops map zone (an estimate for planning, not a measurement): a world vertex
# on the Vita (compact, 36 bytes), 3 indices of 2 bytes a triangle, collision about 48 bytes a triangle (triangle,
# its vertices again and its share of the collision tree), a 128 px DXT texture with mips about 11 KB (video memory)
VERT_B, TRI_B, COLL_B, TEX_KB = 36, 6, 48, 11


def load(path, up):
    print("reading %s ..." % path)
    m = objmesh.read_obj(path, up=up, progress=lambda n: print("  %d million lines" % (n // 1000000)))
    print("  %d triangles, %d vertices, %d materials" % (m.ntris, len(m.pos), len(m.materials)))
    if not m.ntris:
        sys.exit("no triangles in %s" % path)
    return m


def nice_step(span):
    for s in (128, 256, 512, 1024, 2048, 4096, 8192, 16384):
        if span / s <= 14:
            return s
    return 32768


def top_view(mesh, path, size=1600, box=None, title=""):
    """the mesh from above: each pixel the highest point over it, shaded by height and slope, with a grid"""
    p = mesh.pos
    tri = mesh.tri_v
    used = p[np.unique(tri)]
    lo, hi = used.min(0), used.max(0)
    span = max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
    pad = 48
    s = (size - 2 * pad) / span
    # fill each triangle with sample points, about 3 a pixel of its footprint seen from above
    a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
    e1, e2 = b - a, c - a
    px_area = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) * 0.5 * s * s
    counts = np.clip(np.ceil(px_area * 3), 1, 50000).astype(np.int64)
    while counts.sum() > 40_000_000:  # (a huge export: thinner sampling, the hole filling below covers it)
        counts = np.maximum(1, counts // 2)
    rng = np.random.default_rng(1)
    idx = np.repeat(np.arange(len(tri)), counts)
    r1, r2 = rng.random(len(idx)), rng.random(len(idx))
    sq = np.sqrt(r1)
    w0, w1 = 1 - sq, sq * (1 - r2)
    pts = a[idx] * w0[:, None] + b[idx] * w1[:, None] + c[idx] * (1 - w0 - w1)[:, None]
    pts = np.concatenate([used, pts])
    w = int((hi[0] - lo[0]) * s) + 2 * pad
    h = int((hi[1] - lo[1]) * s) + 2 * pad
    px = ((pts[:, 0] - lo[0]) * s + pad).astype(int).clip(0, w - 1)
    py = ((hi[1] - pts[:, 1]) * s + pad).astype(int).clip(0, h - 1)
    zbuf = np.full((h, w), -np.inf)
    np.maximum.at(zbuf, (py, px), pts[:, 2])
    # fill one-pixel holes between points
    filled = zbuf.copy()
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        filled = np.maximum(filled, np.roll(np.roll(zbuf, dy, 0), dx, 1))
    zbuf = np.where(np.isfinite(zbuf), zbuf, filled)
    have = np.isfinite(zbuf)
    zl, zh = (np.percentile(zbuf[have], 2), np.percentile(zbuf[have], 98)) if have.any() else (0, 1)
    t = np.clip((zbuf - zl) / max(zh - zl, 1.0), 0, 1)
    gy, gx = np.gradient(np.where(have, zbuf, zl))
    shade = np.clip(0.75 + (gx - gy) * 0.02, 0.35, 1.15)
    rgb = np.zeros((h, w, 3))
    rgb[..., 0] = 60 + 190 * t
    rgb[..., 1] = 90 + 120 * (1 - abs(t - 0.5) * 2)
    rgb[..., 2] = 200 - 160 * t
    rgb *= shade[..., None]
    rgb[~have] = (22, 22, 26)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    step = nice_step(span)
    for gxv in np.arange(np.ceil(lo[0] / step) * step, hi[0] + 1, step):
        x = (gxv - lo[0]) * s + pad
        d.line([(x, pad), (x, h - pad)], fill=(255, 255, 255), width=1)
        d.text((x + 2, h - pad + 4), "%d" % gxv, fill=(255, 255, 255))
    for gyv in np.arange(np.ceil(lo[1] / step) * step, hi[1] + 1, step):
        y = (hi[1] - gyv) * s + pad
        d.line([(pad, y), (w - pad, y)], fill=(255, 255, 255), width=1)
        d.text((2, y + 2), "%d" % gyv, fill=(255, 255, 255))
    if box:
        x0, y0, x1, y1 = box
        d.rectangle([((x0 - lo[0]) * s + pad, (hi[1] - y1) * s + pad), ((x1 - lo[0]) * s + pad, (hi[1] - y0) * s + pad)],
                    outline=(255, 60, 60), width=3)
    d.text((pad, 8), "%s  x right, y up; grid every %d units; colour = height %.0f (blue) to %.0f (red)"
           % (title, step, zl, zh), fill=(255, 255, 255))
    img.save(path)
    return lo, hi


def survey(a):
    m = load(a.obj, a.up)
    os.makedirs(a.out, exist_ok=True)
    lo, hi = m.pos.min(0), m.pos.max(0)
    spans = hi - lo
    lines = ["survey of %s (read with --up %s)" % (os.path.basename(a.obj), a.up),
             "triangles %d, vertices %d, materials %d" % (m.ntris, len(m.pos), len(m.materials)),
             "bounds x %.0f .. %.0f (%.0f), y %.0f .. %.0f (%.0f), z %.0f .. %.0f (%.0f)"
             % (lo[0], hi[0], spans[0], lo[1], hi[1], spans[1], lo[2], hi[2], spans[2])]
    if spans[2] > min(spans[0], spans[1]):
        lines.append("NOTE: the height (z) range is bigger than the ground range: this export may be y-up. "
                     "If survey.png looks like a side view, run again with --up y.")
    n, area = objmesh.face_normals(m)
    up_area = area[n[:, 2] > 0.7].sum() / max(area.sum(), 1)
    lines.append("%.0f%% of the surface faces up (floors, ground)" % (100 * up_area))
    top_view(m, os.path.join(a.out, "survey.png"), title="whole export")
    lines.append("survey.png: pick your area on the grid, then run crop with --box X0 Y0 X1 Y1")
    open(os.path.join(a.out, "survey.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


def find_texture(mesh, name):
    """the colour texture of a material: the MTL's map_Kd, made absolute, if the file exists"""
    entry = mesh.mtl.get(name, {})
    for key in ("map_kd", "map_ka"):
        if key in entry:
            p = objmesh.resolve_path(mesh.mtl_dir, entry[key])
            if p:
                return p, entry[key]
            return None, entry[key]
    return None, None


def crop(a):
    m = load(a.obj, a.up)
    os.makedirs(a.out, exist_ok=True)
    x0, y0, x1, y1 = a.box
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    p = m.pos
    cen = (p[m.tri_v[:, 0]] + p[m.tri_v[:, 1]] + p[m.tri_v[:, 2]]) / 3.0
    keep = (cen[:, 0] >= x0) & (cen[:, 0] <= x1) & (cen[:, 1] >= y0) & (cen[:, 1] <= y1)
    if a.zmin is not None:
        keep &= cen[:, 2] >= a.zmin
    if a.zmax is not None:
        keep &= cen[:, 2] <= a.zmax
    n, area = objmesh.face_normals(m)
    keep &= area > 1e-4  # zero-area triangles carry nothing
    if not keep.any():
        sys.exit("no triangles in that box: check the numbers against survey.png")
    sub = objmesh.subset(m, keep)
    objmesh.write_obj(sub, os.path.join(a.out, "area.obj"),
                      "cut by cut_area.py from %s, box %g %g %g %g, z-up game units"
                      % (os.path.basename(a.obj), x0, y0, x1, y1))
    top_view(sub, os.path.join(a.out, "area.png"), size=1200, title="cut area")
    # render vertices: unique position + uv + normal corners (what the compiled world stores)
    corners = np.stack([sub.tri_v.ravel(), sub.tri_t.ravel(), sub.tri_n.ravel()], 1)
    rverts = len(np.unique(corners, axis=0))
    sn, sarea = objmesh.face_normals(sub)
    lo, hi = sub.pos.min(0), sub.pos.max(0)
    rep = ["cut_area.py report", "source %s, read with --up %s" % (os.path.basename(a.obj), a.up),
           "box x %g .. %g, y %g .. %g%s" % (x0, x1, y0, y1, "" if a.zmin is None and a.zmax is None else
                                             ", z %s .. %s" % (a.zmin, a.zmax)),
           "area bounds x %.0f .. %.0f, y %.0f .. %.0f, z %.0f .. %.0f" % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]),
           "triangles %d of %d (%.1f%%), positions %d, render vertices %d"
           % (sub.ntris, m.ntris, 100.0 * sub.ntris / m.ntris, len(sub.pos), rverts),
           "surface facing up %.0f%%, walls %.0f%%, facing down %.0f%%"
           % tuple(100 * sarea[mask].sum() / max(sarea.sum(), 1) for mask in
                   (sn[:, 2] > 0.7, abs(sn[:, 2]) <= 0.7, sn[:, 2] < -0.7)), ""]
    # materials and their textures
    counts = collections.Counter(sub.tri_m.tolist())
    found = 0
    rep.append("materials %d (triangles, texture):" % len(sub.materials))
    for i, name in sorted(enumerate(sub.materials), key=lambda t: -counts[t[0]]):
        path, raw = find_texture(sub, name)
        found += path is not None
        rep.append("  %-48s %7d  %s" % (name, counts[i], os.path.basename(path) if path else
                                        ("MISSING " + raw if raw else "no map_Kd")))
    rep.append("textures found %d of %d" % (found, len(sub.materials)))
    # props
    props = []
    if a.models:
        for model, o, ang, sc in objmesh.static_models(a.models, a.up):
            if x0 <= o[0] <= x1 and y0 <= o[1] <= y1 and (a.zmin is None or o[2] >= a.zmin) \
                    and (a.zmax is None or o[2] <= a.zmax):
                props.append((model, o, ang, sc))
        with open(os.path.join(a.out, "area_models.txt"), "w") as f:
            f.write("# model  origin x y z  angles p y r  scale  (static models inside the box)\n")
            for model, o, ang, sc in props:
                f.write("%s %.3f %.3f %.3f %.3f %.3f %.3f %.4f\n" % ((model,) + o + ang + (sc,)))
        kinds = collections.Counter(pm[0] for pm in props)
        rep += ["", "props in the box: %d placements of %d different models (area_models.txt)" % (len(props), len(kinds))]
        rep += ["  %-48s x%d" % (k, v) for k, v in kinds.most_common(15)]
        if len(kinds) > 15:
            rep.append("  ... %d more" % (len(kinds) - 15))
    # size estimate
    world = (rverts * VERT_B + sub.ntris * TRI_B) / 1048576.0
    coll = sub.ntris * COLL_B / 1048576.0
    tex = found * TEX_KB / 1024.0
    rep += ["", "rough Vita size (an estimate from counts, not a measurement; the converter measures the real one):",
            "  world %.1f MB + collision %.1f MB = %.1f MB of zone memory for the geometry alone" % (world, coll,
                                                                                                  world + coll),
            "  textures about %.1f MB of video memory at the converter's 128 px" % tex,
            "  the converter allows a custom map %.0f MB of zone memory (%.0f MB with its big-map steps) and %.0f MB of "
            "video memory; props, sounds, weapons and scripts come on top of the geometry. For comparison, Der Berg's "
            "world took 35 MB and its collision 8 MB." % (MAP_BUDGET_MB, BIG_MAP_MB, GPU_BUDGET_MB)]
    if world + coll > 50:
        rep.append("  WARNING: the geometry alone is large for the Vita; a smaller box, or simplifying it in step 3, "
                   "is likely needed")
    open(os.path.join(a.out, "report.txt"), "w").write("\n".join(rep) + "\n")
    print("\n".join(rep))
    top_view(m, os.path.join(a.out, "survey_box.png"), title="whole export, cut box in red", box=(x0, y0, x1, y1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("survey")
    s.add_argument("obj")
    s.add_argument("out")
    s.add_argument("--up", choices=("z", "y"), default="z")
    c = sp.add_parser("crop")
    c.add_argument("obj")
    c.add_argument("out")
    c.add_argument("--box", type=float, nargs=4, required=True, metavar=("X0", "Y0", "X1", "Y1"))
    c.add_argument("--zmin", type=float)
    c.add_argument("--zmax", type=float)
    c.add_argument("--models", help="the .map Husky wrote next to the OBJ (static model placements)")
    c.add_argument("--up", choices=("z", "y"), default="z")
    a = ap.parse_args()
    survey(a) if a.cmd == "survey" else crop(a)


if __name__ == "__main__":
    main()
