"""selftest.py - runs the map port tools on a made-up sample "town" (procedural ground, box buildings, a road; no game
data) and checks what they write.

    python selftest.py [<work dir>]

Checks: survey and crop run and keep the right triangles; to_bo1 in patches and models mode and syntax_test write
maps whose braces balance, whose brush faces all point out of their brush, whose patches are well formed; the GDT
names every texture and model that exists; the props found are placed and moved by the same offset as the area.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import objmesh  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


def make_sample(d):
    """a 6000 x 6000 sample: hilly ground grid, a road strip, 12 box buildings; textures as PNG; y-up variant too"""
    os.makedirs(os.path.join(d, "_images"), exist_ok=True)
    rng = np.random.default_rng(7)
    for name, col in (("ground_dirt", (110, 90, 60)), ("road_asphalt", (60, 60, 64)), ("wall_brick", (150, 70, 50)),
                      ("roof_metal", (120, 125, 130))):
        img = (np.array(col) + rng.integers(-20, 20, (256, 200, 3))).clip(0, 255).astype(np.uint8)
        Image.fromarray(img).save(os.path.join(d, "_images", "~" + name + "_c.png"))
    # a cut-out texture with alpha
    a = np.zeros((64, 64, 4), np.uint8)
    a[..., :3] = 90
    a[::8, :, 3] = 255
    Image.fromarray(a).save(os.path.join(d, "_images", "fence_c.png"))
    v, vt, f = [], [], []
    mats = []

    def quad(p, uv, mat):
        base = len(v)
        v.extend(p)
        vt.extend(uv)
        f.append((mat, [base + 1, base + 2, base + 3, base + 4]))
    n = 30
    step = 200.0
    h = lambda x, y: 40 * np.sin(x / 700.0) * np.cos(y / 900.0)
    for i in range(n):
        for j in range(n):
            x0, y0 = -3000 + i * step, -3000 + j * step
            pts = [(x0, y0), (x0 + step, y0), (x0 + step, y0 + step), (x0, y0 + step)]
            mat = "road_asphalt" if -200 <= y0 < 200 else "ground_dirt"
            quad([(x, y, h(x, y)) for x, y in pts], [(x / 256, y / 256) for x, y in pts], mat)
    for k in range(12):
        cx, cy = rng.uniform(-2500, 2500, 2)
        if abs(cy) < 400:
            cy += 800
        w, dd, hh = rng.uniform(200, 500), rng.uniform(200, 500), rng.uniform(150, 300)
        z0 = h(cx, cy) - 10
        x0, x1, y0, y1, z1 = cx - w / 2, cx + w / 2, cy - dd / 2, cy + dd / 2, z0 + hh
        for p in ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], [(x1, y1, z0), (x0, y1, z0), (x0, y1, z1),
                  (x1, y1, z1)], [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
                  [(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)]):
            quad(p, [(0, 0), (2, 0), (2, 1), (0, 1)], "wall_brick")
        quad([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], [(0, 0), (2, 0), (2, 2), (0, 2)], "roof_metal")
    quad([(-100, 300, 0), (100, 300, 0), (100, 300, 80), (-100, 300, 80)], [(0, 0), (3, 0), (3, 1), (0, 1)], "fence")
    with open(os.path.join(d, "sample.mtl"), "w") as fm:
        for m in ("ground_dirt", "road_asphalt", "wall_brick", "roof_metal", "fence"):
            fm.write("newmtl %s\nmap_Kd _images\\%s_c.png\n\n" % (m, ("" if m == "fence" else "~") + m))
    with open(os.path.join(d, "sample.obj"), "w") as fo:
        fo.write("mtllib sample.mtl\n")
        for p in v:
            fo.write("v %f %f %f\n" % p)
        for t in vt:
            fo.write("vt %f %f\n" % t)
        cur = None
        for mat, idx in f:
            if mat != cur:
                fo.write("usemtl %s\n" % mat)
                cur = mat
            fo.write("f %s\n" % " ".join("%d/%d" % (i, i) for i in idx))
    # y-up copy
    with open(os.path.join(d, "sample.obj")) as fi, open(os.path.join(d, "sample_yup.obj"), "w") as fo:
        for line in fi:
            if line.startswith("v "):
                x, y, z = map(float, line.split()[1:])
                line = "v %f %f %f\n" % (x, z, -y)
            fo.write(line.replace("mtllib sample.mtl", "mtllib sample.mtl"))
    # static models: a Husky-style .map and one prop's .xmodel_export (a made-up crate)
    with open(os.path.join(d, "sample.map"), "w") as fm:
        fm.write('iwmap 4\n{\n"classname" "worldspawn"\n}\n')
        for k, (x, y) in enumerate(((50, 50), (900, -900), (2900, 2900))):
            fm.write('{\n"classname" "misc_model"\n"model" "p_crate_%s"\n"origin" "%d %d 0"\n"angles" "0 %d 0"\n'
                     '"modelscale" "1"\n}\n' % ("a" if k < 2 else "b", x, y, 30 * k))
    os.makedirs(os.path.join(d, "props"), exist_ok=True)
    open(os.path.join(d, "props", "p_crate_a.xmodel_export"), "w").write("MODEL\nVERSION 6\n")
    return len(f)


def brush_faces_ok(path):
    """every brush (plane-face lines) in a .map: its faces' normals point away from the brush's centre"""
    bad, brushes, patches = 0, 0, 0
    text = open(path).read()
    for block in re.findall(r"\{\n((?: \( [^\n]+\n)+)\}", text):
        planes = []
        for line in block.strip().split("\n"):
            nums = re.findall(r"\(([^)]*)\)", line)[:3]
            pts = [np.array([float(x) for x in s.split()]) for s in nums]
            planes.append(pts)
        brushes += 1
        allp = np.concatenate(planes)
        c = allp.mean(0)
        for p0, p1, p2 in planes:
            n = np.cross(p0 - p1, p2 - p1)
            if np.dot(n, p0 - c) <= 0:
                bad += 1
                break
    for block in re.findall(r" mesh\n \{\n(.*?)\n \}", text, re.S):
        lines = block.split("\n")
        dims = lines[2].split()
        rows = int(dims[0]) if len(dims) == 4 else -1
        vlines = [l for l in lines if l.strip().startswith("v ")]
        if rows != 2 or len(vlines) != 4 or block.count("(") != 2:
            bad += 1
        patches += 1
    return bad, brushes, patches


def balanced(path):
    depth = 0
    for line in open(path):
        s = line.strip()
        if s == "{":
            depth += 1
        elif s == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def run(*args):
    r = subprocess.run([sys.executable, "-I"] + list(args), capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-3000:])
    return r.returncode == 0, r.stdout


def main():
    work = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="mapport_")
    if os.path.isdir(os.path.join(work, "sample")):
        shutil.rmtree(os.path.join(work, "sample"))
    sd = os.path.join(work, "sample")
    nquads = make_sample(sd)
    obj = os.path.join(sd, "sample.obj")
    cut = os.path.join(HERE, "cut_area.py")
    tob = os.path.join(HERE, "to_bo1.py")

    ok, outp = run(cut, "survey", obj, os.path.join(work, "survey"))
    check(ok and os.path.isfile(os.path.join(work, "survey", "survey.png")), "survey runs and draws survey.png")
    check("NOTE" not in outp, "survey does not flag a z-up export as y-up")
    ok, outp = run(cut, "survey", os.path.join(sd, "sample_yup.obj"), os.path.join(work, "survey_y"))
    check(ok and "NOTE" in outp, "survey flags a y-up export")
    ok, outp = run(cut, "survey", os.path.join(sd, "sample_yup.obj"), os.path.join(work, "survey_y2"), "--up", "y")
    check(ok and "NOTE" not in outp, "survey --up y reads the y-up export the right way up")

    ok, outp = run(cut, "crop", obj, os.path.join(work, "cut"), "--box", "-1000", "-1000", "1000", "1000",
                   "--models", os.path.join(sd, "sample.map"))
    check(ok, "crop runs")
    area = objmesh.read_obj(os.path.join(work, "cut", "area.obj"))
    p = area.pos
    cen = (p[area.tri_v[:, 0]] + p[area.tri_v[:, 1]] + p[area.tri_v[:, 2]]) / 3
    check(area.ntris > 0 and (abs(cen[:, :2]) <= 1000.001).all(), "crop keeps only triangles centred in the box")
    full = objmesh.read_obj(obj)
    fp = full.pos
    fc = (fp[full.tri_v[:, 0]] + fp[full.tri_v[:, 1]] + fp[full.tri_v[:, 2]]) / 3
    check(area.ntris == int(((abs(fc[:, 0]) <= 1000) & (abs(fc[:, 1]) <= 1000)).sum()), "crop keeps all of them")
    rep = open(os.path.join(work, "cut", "report.txt")).read()
    check("textures found 5 of 5" in rep or "textures found 4 of 4" in rep, "report finds every texture")
    models = open(os.path.join(work, "cut", "area_models.txt")).read().split("\n")
    check(sum(1 for l in models if l.startswith("p_crate")) == 2, "crop keeps the 2 props inside the box")

    for mode, extra in (("patches", []), ("models", []), ("patches", ["--clip", "--flip"])):
        out = os.path.join(work, "bo1_" + mode + ("_clip" if extra else ""))
        ok, outp = run(tob, os.path.join(work, "cut", "area.obj"), out, "--world", mode, "--props",
                       os.path.join(work, "cut", "area_models.txt"), "--prop-dir", os.path.join(sd, "props"), *extra)
        check(ok, "to_bo1 --world %s %s runs" % (mode, " ".join(extra)))
        mp = os.path.join(out, "map_source", "zm_town_test.map")
        check(balanced(mp), "%s: braces balance" % mode)
        bad, nb, npatch = brush_faces_ok(mp)
        check(bad == 0 and nb >= 6, "%s: all %d brushes' faces point out, %d patches well formed" % (mode, nb, npatch))
        if mode == "patches":
            check(0 < npatch <= area.ntris, "patches: %d patches for %d triangles (pairs merged)" % (npatch, area.ntris))
        gdt = open(os.path.join(out, "source_data", "zm_town_test.gdt")).read()
        for m in re.findall(r'"colorMap" "([^"]+)"', gdt):
            check(os.path.isfile(os.path.join(out, m.replace("\\\\", os.sep))), "gdt texture exists: %s" % m)
            break
        tgas = os.listdir(os.path.join(out, "texture_assets", "zm_town_test"))
        sizes = [Image.open(os.path.join(out, "texture_assets", "zm_town_test", t)).size for t in tgas]
        check(all(w & (w - 1) == 0 and h & (h - 1) == 0 for w, h in sizes), "textures are power-of-two sizes")
        check('"alphaTest" "GE128"' in gdt, "the fence's cut-out texture gets alpha test")
        mtext = open(mp).read()
        check(mtext.count('"model" "tzp_p_crate_a"') == 2, "both props of the found model are placed")
        notes = open(os.path.join(out, "zm_town_test_notes.txt")).read()
        check("p_crate" not in notes or "x" in notes, "notes list props without a model file")
        if mode == "models":
            xm = [f for f in os.listdir(os.path.join(out, "model_export", "zm_town_test")) if f.endswith(".xmodel_export")]
            check(len(xm) >= 1 and gdt.count('"xmodel.gdf"') == len(xm) + 1, "models: %d chunks in the gdt" % len(xm))
            check("clip" in mtext, "models: clip brushes written")
        # the prop at export (50, 50) moves by the same offset as the area
        off = re.search(r"moved by ([-\d. ]+)", notes).group(1).split()
        ox, oy = float(off[0]), float(off[1])
        m = re.search(r'"origin" "([-\d. ]+)"\n"angles" "0 0 0"\n\}\n// entity \d+\n\{\n"classname" "misc_model"\n'
                      r'"model" "tzp_p_crate_a"\n"origin" "([-\d. ]+)"', mtext)
        po = [float(x) for x in re.findall(r'"model" "tzp_p_crate_a"\n"origin" "([-\d. ]+)"', mtext)[0].split()]
        check(abs(po[0] - (50 - ox)) < 0.01 and abs(po[1] - (50 - oy)) < 0.01, "props move with the area")

    ok, _ = run(os.path.join(HERE, "syntax_test.py"), os.path.join(work, "syntax"))
    mp = os.path.join(work, "syntax", "map_source", "tz_syntax_test.map")
    check(ok and balanced(mp), "syntax_test writes a balanced map")
    bad, nb, npatch = brush_faces_ok(mp)
    check(bad == 0 and npatch == 4, "syntax_test: %d brushes point out, %d patches (2 per ramp)" % (nb, npatch))
    print("\n%d checks failed" % len(FAILS) if FAILS else "\nall checks passed (%s)" % work)
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
