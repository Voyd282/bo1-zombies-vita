"""to_bo1.py - step 3 of the map port: turn a cut-out area (cut_area.py crop) into sources for the Black Ops 1 Mod Tools.

    python to_bo1.py <area.obj> <out dir> [--name zm_town_test] [--world patches|models] [--clip] [--flip]
                     [--props <area_models.txt> --prop-dir <folder of .xmodel_export files>] [--spawn X Y Z]

<out dir> gets the Mod Tools' own folder layout, so you can copy its folders over your Black Ops root (the folder
with BlackOps.exe and the Mod Tools' bin, map_source, raw ... folders):

  map_source/<name>.map            the map for Radiant: the area, a sealed box around it, a player start, 4 zombies
                                   start points (initial_spawn_points structs) and a sun
  texture_assets/<name>/*.tga      the area's textures as TGA (power-of-two sizes, at most --tex-max)
  source_data/<name>.gdt           the Asset Manager entries: one material per texture (and one xmodel per chunk in
                                   models mode, and per prop with --props)
  model_export/<name>/*.xmodel_export   models mode: the area as rigid models; --props: the props found
  mods/<name>/mod.arena            the map's entry for the game's and the Vita converter's map list
  <name>_notes.txt                 what was written, the material table, the offset the area was moved by, and the
                                   first things to check

--world patches (default): every triangle, or pair of triangles that make a flat four-sided shape, becomes a 2x2
  terrain patch ("mesh") in the world: lit by the compiler's lightmaps, and solid like the game's own terrain.
--world models: the area as rigid models (static misc_model entities, cut into chunks), plus collision (--clip).
--clip: invisible collision made of thin clip brushes under a simplified copy of the surface (always on in models
  mode). Use it with patches if the patches turn out not to be solid.
--flip: turns every patch over (use it when syntax_test.map shows that ramp B, not ramp A, is the right way up).

Coordinates: the area is moved so its centre is at x 0, y 0 and its lowest point at z 0 (--no-recenter keeps the
export's own numbers); the offset is in the notes, and props are moved by the same amount.

Not checked here (no Mod Tools in this environment): the exact patch syntax Radiant expects, the GDT keys, and the
worldspawn sun keys. Compile syntax_test.map first: it uses the same writers on a tiny map.

Everything this writes is made from your own game export and stays on your PC: don't share it.
Needs Python 3.8+ with numpy and Pillow (pip install numpy pillow).
"""
import argparse
import collections
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objmesh  # noqa: E402

CAULK, CLIP = "caulk", "clip"
SURFACE_WORDS = [("grass", "grass"), ("foliage", "foliage"), ("leaf", "foliage"), ("tree", "bark"),
                 ("bark", "bark"), ("dirt", "dirt"), ("mud", "mud"), ("sand", "sand"), ("gravel", "gravel"),
                 ("rock", "rock"), ("stone", "rock"), ("cliff", "rock"), ("snow", "snow"), ("ice", "ice"),
                 ("water", "water"), ("glass", "glass"), ("window", "glass"), ("wood", "wood"), ("plank", "wood"),
                 ("metal", "metal"), ("steel", "metal"), ("rust", "metal"), ("tin", "metal"), ("brick", "brick"),
                 ("asphalt", "asphalt"), ("road", "asphalt"), ("tar", "asphalt"), ("carpet", "carpet"),
                 ("cloth", "cloth"), ("fabric", "cloth"), ("paper", "paper"), ("plaster", "plaster"),
                 ("drywall", "plaster"), ("tile", "ceramic"), ("concrete", "concrete"), ("cement", "concrete")]


# ---- small vector helpers -----------------------------------------------------------------------------------------
def fmt(v):
    out = []
    for c in v:
        r = round(float(c), 3)
        out.append(str(int(r)) if r == int(r) else ("%.3f" % r).rstrip("0").rstrip("."))
    return " ".join(out)


def plane_points(pts, outward):
    """three of a face's points ordered so that cross(p0 - p1, p2 - p1) points along outward (the order the CoD map
    format uses for a brush face)"""
    p0, p1, p2 = (np.asarray(p, float) for p in pts[:3])
    if np.dot(np.cross(p0 - p1, p2 - p1), outward) < 0:
        p0, p2 = p2, p0
    return p0, p1, p2


def brush_lines(faces, mat, units=64):
    """a convex brush from [(three points on the face, outward normal)] -> .map lines"""
    out = ["{"]
    for pts, n in faces:
        p0, p1, p2 = plane_points(pts, n)
        out.append(" ( %s ) ( %s ) ( %s ) %s %d %d 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0"
                   % (fmt(p0), fmt(p1), fmt(p2), mat, units, units))
    out.append("}")
    return out


def box_brush(mn, mx, mat, inner_mat=None, inner_face=None):
    """an axis-aligned brush; inner_face ('top', 'bottom', ...) gets inner_mat"""
    (x0, y0, z0), (x1, y1, z1) = mn, mx
    faces = {"top": ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1)], (0, 0, 1)),
             "bottom": ([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0)], (0, 0, -1)),
             "north": ([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1)], (0, 1, 0)),
             "south": ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1)], (0, -1, 0)),
             "east": ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1)], (1, 0, 0)),
             "west": ([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1)], (-1, 0, 0))}
    out = ["{"]
    for name, (pts, n) in faces.items():
        p0, p1, p2 = plane_points(pts, n)
        m = inner_mat if name == inner_face and inner_mat else mat
        out.append(" ( %s ) ( %s ) ( %s ) %s 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0"
                   % (fmt(p0), fmt(p1), fmt(p2), m))
    out.append("}")
    return out


# ---- materials and textures ---------------------------------------------------------------------------------------
def pow2_floor(n, lo=4):
    p = lo
    while p * 2 <= n:
        p *= 2
    return p


def convert_texture(src, dst, tex_max):
    """PNG/TGA/DDS -> TGA at power-of-two size; -> (width, height, alpha_test)"""
    img = Image.open(src)
    img.load()
    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    img = img.convert("RGBA" if has_alpha else "RGB")
    alpha_test = False
    if has_alpha:
        a = np.asarray(img)[..., 3]
        if a.min() >= 250:
            img = img.convert("RGB")
        else:
            mid = ((a > 16) & (a < 240)).mean()
            alpha_test = mid < 0.10  # mostly fully clear or fully solid: a cut-out (fences, leaves, signs)
    w, h = img.size
    nw, nh = min(pow2_floor(w), tex_max), min(pow2_floor(h), tex_max)
    if (nw, nh) != (w, h):
        img = img.resize((nw, nh), Image.LANCZOS)
    img.save(dst)
    return nw, nh, alpha_test


def missing_texture(dst):
    """a grey checker for materials whose texture was not found (made here, not from any game)"""
    n = 64
    yy, xx = np.mgrid[0:n, 0:n]
    c = np.where(((xx // 8) + (yy // 8)) % 2 == 0, 150, 110).astype(np.uint8)
    Image.fromarray(np.stack([c, c, c], -1)).save(dst)


def surface_type(name):
    low = name.lower()
    for word, st in SURFACE_WORDS:
        if word in low:
            return st
    return "concrete"


def build_materials(mesh, name, out, tex_max):
    """-> list of dicts per mesh material: name (game), src, tga, size, alpha_test, surface"""
    tex_dir = os.path.join(out, "texture_assets", name)
    os.makedirs(tex_dir, exist_ok=True)
    used = set()
    mats = []
    missing_made = False
    for mname in mesh.materials:
        game = objmesh.sanitize(mname)
        base, k = game, 2
        while game in used:
            game = "%s_%d" % (base[:56], k)
            k += 1
        used.add(game)
        entry = mesh.mtl.get(mname, {})
        src = None
        for key in ("map_kd", "map_ka"):
            if key in entry:
                src = objmesh.resolve_path(mesh.mtl_dir, entry[key])
                if src:
                    break
        info = {"obj": mname, "name": game, "src": src, "surface": surface_type(mname), "alpha_test": False}
        if src:
            tga = os.path.join(tex_dir, game + "_c.tga")
            try:
                w, h, at = convert_texture(src, tga, tex_max)
                info.update(tga=tga, size=(w, h), alpha_test=at)
            except Exception as e:  # an unreadable file: the checker instead
                info["error"] = str(e)
                src = None
        if not src:
            tga = os.path.join(tex_dir, "tz_missing_c.tga")
            if not missing_made:
                missing_texture(tga)
                missing_made = True
            info.update(tga=tga, size=(64, 64), missing=True)
        mats.append(info)
    return mats


def gdt_path(out, p):
    return os.path.relpath(p, out).replace("/", "\\").replace("\\", "\\\\")


def write_gdt(path, out, mats, models):
    """Asset Manager source: one material per texture, one rigid xmodel per model file. GDT text layout:
    "asset" ( "type.gdf" ) { "key" "value" ... } inside one pair of braces, backslashes doubled."""
    lines = ["{"]
    for m in mats:
        lines += ['\t"%s" ( "material.gdf" )' % m["name"], "\t{",
                  '\t\t"materialType" "world phong"',
                  '\t\t"colorMap" "%s"' % gdt_path(out, m["tga"]),
                  '\t\t"surfaceType" "%s"' % m["surface"]]
        if m["alpha_test"]:
            lines.append('\t\t"alphaTest" "GE128"')
        lines.append("\t}")
    for mname, fpath in models:
        rel = os.path.relpath(fpath, os.path.join(out, "model_export")).replace("/", "\\").replace("\\", "\\\\")
        lines += ['\t"%s" ( "xmodel.gdf" )' % mname, "\t{", '\t\t"filename" "%s"' % rel, '\t\t"type" "rigid"', "\t}"]
    lines.append("}")
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


# ---- world as patches ---------------------------------------------------------------------------------------------
def pair_quads(mesh, fn):
    """greedy pairs of triangles that share an edge, have the same material and uvs on it, lie in one plane and make
    a convex four-sided shape -> list of (tri, other tri or -1, the other's far corner)"""
    tv, tt, tm = mesh.tri_v, mesh.tri_t, mesh.tri_m
    edge = {}
    for t in range(len(tv)):
        for k in range(3):
            edge.setdefault((tv[t, k], tv[t, (k + 1) % 3]), []).append((t, k))
    used = np.zeros(len(tv), bool)
    out = []
    p = mesh.pos
    for t in range(len(tv)):
        if used[t]:
            continue
        used[t] = True
        best = None
        for k in range(3):
            a, b = tv[t, k], tv[t, (k + 1) % 3]
            for (o, ok) in edge.get((b, a), ()):
                if used[o] or tm[o] != tm[t] or np.dot(fn[o], fn[t]) < 0.9995:
                    continue
                # the shared corners must carry the same uvs in both triangles
                if tt[t, k] != tt[o, (ok + 1) % 3] or tt[t, (k + 1) % 3] != tt[o, ok]:
                    continue
                far = (ok + 2) % 3
                # the shape t[k+2], t[k], o[far], t[k+1]: convex when every turn goes the same way
                c = tv[t, (k + 2) % 3]
                quad = [p[c], p[a], p[tv[o, far]], p[b]]
                turns = [np.dot(np.cross(quad[(i + 1) % 4] - quad[i], quad[(i + 2) % 4] - quad[(i + 1) % 4]), fn[t])
                         for i in range(4)]
                if min(turns) > 1e-6:
                    best = (k, o, far)
                    break
            if best:
                break
        if best:
            k, o, far = best
            used[o] = True
            out.append((t, k, o, far))
        else:
            out.append((t, 0, -1, -1))
    return out


def lm_coords(pts, n, lm_scale):
    """planar lightmap coordinates on the plane the normal faces most"""
    ax = int(np.argmax(np.abs(n)))
    u, v = [i for i in range(3) if i != ax]
    return [(q[u] / lm_scale, q[v] / lm_scale) for q in pts]


def patch_lines(mat, grid, lm_scale, n):
    """a 2x2 terrain patch: grid [[(pos, uv), (pos, uv)], [(pos, uv), (pos, uv)]] in cyclic order
    row0[0], row0[1], row1[1], row1[0]"""
    flat = [c[0] for row in grid for c in row]
    lms = lm_coords(flat, n, lm_scale)
    out = ["{", " mesh", " {", "  %s" % mat, "  lightmap_gray", "  2 2 16 8"]
    i = 0
    for row in grid:
        out.append("  (")
        for pos, uv in row:
            out.append("   v %s t %s %s" % (fmt(pos), fmt(uv), fmt(lms[i])))
            i += 1
        out.append("  )")
    out += [" }", "}"]
    return out


def world_patches(mesh, mats, uv_scale, lm_scale, flip):
    fn, area = objmesh.face_normals(mesh)
    groups = pair_quads(mesh, fn)
    has_uv = len(mesh.uv) > 0

    def corner(t, k):
        pos = mesh.pos[mesh.tri_v[t, k]]
        ti = mesh.tri_t[t, k]
        uv = mesh.uv[ti] if has_uv and ti >= 0 else pos[:2] / 128.0
        return pos, (uv[0] * uv_scale, -uv[1] * uv_scale)
    lines = []
    quads = 0
    for t, k, o, far in groups:
        a, b, c = corner(t, k), corner(t, (k + 1) % 3), corner(t, (k + 2) % 3)
        if o >= 0:
            d = corner(o, far)
            quads += 1
            # cyclic order c, a, d, b (the far corner of the second triangle sits between a and b)
            cyc = [c, a, d, b]
        else:
            cyc = [a, b, c, c]
        if flip:
            cyc = [cyc[0], cyc[3], cyc[2], cyc[1]]
        grid = [[cyc[0], cyc[1]], [cyc[3], cyc[2]]]
        lines += patch_lines(mats[mesh.tri_m[t]]["name"], grid, lm_scale, fn[t])
    return lines, len(groups), quads


# ---- world as models ----------------------------------------------------------------------------------------------
def write_xmodel_export(path, name, verts, tris, normals, uvs, mat_idx, mat_names, textures):
    """XMODEL_EXPORT version 6, rigid, one bone. tris counter-clockwise from the front (OBJ order); the format's faces
    run the other way, so each is written flipped"""
    out = ["// %s, written by to_bo1.py %s" % (name, time.strftime("%Y-%m-%d")), "", "MODEL", "VERSION 6", "",
           "NUMBONES 1", 'BONE 0 -1 "tag_origin"', "", "BONE 0", "OFFSET 0.000000 0.000000 0.000000",
           "SCALE 1.000000 1.000000 1.000000", "X 1.000000 0.000000 0.000000", "Y 0.000000 1.000000 0.000000",
           "Z 0.000000 0.000000 1.000000", "", "NUMVERTS %d" % len(verts)]
    for i, p in enumerate(verts):
        out += ["VERT %d" % i, "OFFSET %f %f %f" % tuple(p), "BONES 1", "BONE 0 1.000000", ""]
    out.append("NUMFACES %d" % len(tris))
    for f, tri in enumerate(tris):
        out.append("TRI 0 %d 0 0" % mat_idx[f])
        for c in (0, 2, 1):
            out += ["VERT %d" % tri[c], "NORMAL %f %f %f" % tuple(normals[f][c]),
                    "COLOR 1.000000 1.000000 1.000000 1.000000", "UV 1 %f %f" % tuple(uvs[f][c]), ""]
    out += ["NUMOBJECTS 1", 'OBJECT 0 "%s"' % name, "", "NUMMATERIALS %d" % len(mat_names)]
    for i, m in enumerate(mat_names):
        out += ['MATERIAL %d "%s" "lambert" "color:%s"' % (i, m, textures[m]),
                "COLOR 0.000000 0.000000 0.000000 1.000000", "TRANSPARENCY 0.000000 0.000000 0.000000 1.000000",
                "AMBIENTCOLOR 0.000000 0.000000 0.000000 1.000000", "INCANDESCENCE 0.000000 0.000000 0.000000 1.000000",
                "COEFFS 0.800000 0.000000", "GLOW 0.000000 0", "REFRACTIVE 6 1.000000",
                "SPECULARCOLOR -1.000000 -1.000000 -1.000000 1.000000",
                "REFLECTIVECOLOR -1.000000 -1.000000 -1.000000 1.000000", "REFLECTIVE -1 1.000000",
                "BLINN -1.000000 -1.000000", "PHONG -1.000000", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")


def chunk_cells(cen, ids, x0, y0, size, max_tris):
    """split triangle ids into square cells, quartering a cell while it holds more than max_tris"""
    cells = collections.defaultdict(list)
    for i in ids:
        cells[(int((cen[i, 0] - x0) // size), int((cen[i, 1] - y0) // size))].append(i)
    out = []
    for (cx, cy), lst in cells.items():
        if len(lst) > max_tris and size > 64:
            out += chunk_cells(cen, lst, x0 + cx * size, y0 + cy * size, size / 2.0, max_tris)
        else:
            out.append(lst)
    return out


def world_models(mesh, mats, name, out, chunk, max_tris):
    fn, _ = objmesh.face_normals(mesh)
    p = mesh.pos
    cen = (p[mesh.tri_v[:, 0]] + p[mesh.tri_v[:, 1]] + p[mesh.tri_v[:, 2]]) / 3.0
    lo = p.min(0)
    cells = chunk_cells(cen, range(mesh.ntris), lo[0], lo[1], chunk, max_tris)
    mdir = os.path.join(out, "model_export", name)
    os.makedirs(mdir, exist_ok=True)
    textures = {m["name"]: os.path.basename(m["tga"]) for m in mats}
    has_uv, has_n = len(mesh.uv) > 0, len(mesh.nrm) > 0
    models, ents = [], []
    for ci, ids in enumerate(cells):
        ids = np.array(ids)
        origin = np.round(cen[ids].mean(0) / 16.0) * 16.0
        origin[2] = np.floor(p[mesh.tri_v[ids]].reshape(-1, 3)[:, 2].min() / 16.0) * 16.0
        used = np.unique(mesh.tri_v[ids])
        table = {v: i for i, v in enumerate(used)}
        verts = p[used] - origin
        tris, norms, uvs, midx = [], [], [], []
        local = sorted({mesh.tri_m[i] for i in ids})
        lmap = {m: i for i, m in enumerate(local)}
        for i in ids:
            tris.append([table[v] for v in mesh.tri_v[i]])
            norms.append([mesh.nrm[n] if has_n and n >= 0 else fn[i] for n in mesh.tri_n[i]])
            uvs.append([mesh.uv[t] if has_uv and t >= 0 else (0.0, 0.0) for t in mesh.tri_t[i]])
            midx.append(lmap[mesh.tri_m[i]])
        mname = "%s_chunk%03d" % (objmesh.sanitize(name, prefix="")[:40], ci)
        fpath = os.path.join(mdir, mname + ".xmodel_export")
        write_xmodel_export(fpath, mname, verts, tris, norms, uvs, midx, [mats[m]["name"] for m in local], textures)
        models.append((mname, fpath))
        ents.append({"classname": "misc_model", "model": mname, "origin": fmt(origin), "angles": "0 0 0"})
    return models, ents


# ---- collision ----------------------------------------------------------------------------------------------------
def clip_brushes(mesh, cell, thickness):
    """a simplified copy of the surface (corners snapped to a grid of cell units, triangles that collapse dropped)
    made into thin clip brushes: each triangle pushed thickness units back along its normal into a 5-sided prism"""
    q = np.round(mesh.pos / cell) * cell
    tri = mesh.tri_v
    a, b, c = q[tri[:, 0]], q[tri[:, 1]], q[tri[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    ok = ln > cell * cell * 0.25
    keys = set()
    lines = []
    count = 0
    for i in np.nonzero(ok)[0]:
        key = tuple(sorted(map(tuple, (a[i], b[i], c[i]))))
        if key in keys:
            continue
        keys.add(key)
        nn = n[i] / ln[i]
        top = [a[i], b[i], c[i]]
        bot = [v - nn * thickness for v in top]
        faces = [(top, nn), (bot, -nn)]
        cen = (a[i] + b[i] + c[i]) / 3.0
        for k in range(3):
            p0, p1 = top[k], top[(k + 1) % 3]
            side = np.cross(p1 - p0, nn)
            if np.dot(side, p0 - cen) < 0:
                side = -side
            faces.append(([p0, p1, bot[k]], side))
        lines += brush_lines(faces, CLIP)
        count += 1
    return lines, count


# ---- the map --------------------------------------------------------------------------------------------------------
def pick_spawn(mesh):
    """the middle of a big, low floor triangle near the area's centre (use --spawn to choose it yourself)"""
    fn, area = objmesh.face_normals(mesh)
    p = mesh.pos
    cen = (p[mesh.tri_v[:, 0]] + p[mesh.tri_v[:, 1]] + p[mesh.tri_v[:, 2]]) / 3.0
    floor = (fn[:, 2] > 0.85) & (area > 64)
    if not floor.any():
        floor = fn[:, 2] > 0.5
    mid = (p.min(0) + p.max(0)) / 2.0
    d = np.linalg.norm(cen[:, :2] - mid[:2], axis=1)
    # near the centre, big, and low (street level: a roof faces up too, and a start on a roof is no use)
    zmin = cen[floor, 2].min()
    score = np.where(floor, d - np.sqrt(area) + 4.0 * (cen[:, 2] - zmin), np.inf)
    i = int(np.argmin(score))
    return cen[i] + np.array([0, 0, 4.0])


def entity_lines(e, brushes=None):
    out = ["{"] + ['"%s" "%s"' % (k, v) for k, v in e.items()]
    if brushes:
        out += brushes
    return out + ["}"]


def write_map(path, world_lines, sealed, ents):
    out = ["iwmap 4", '"000_Global" flags  active', '"The Map" flags ', "// entity 0", "{",
           '"classname" "worldspawn"', '"_color" "1 1 1"', '"ambient" "0.20"', '"sundirection" "-50 135 0"',
           '"suncolor" "1 0.96 0.88"', '"sunlight" "1.4"']
    n = 0
    for chunk in (sealed, world_lines):
        brush = []
        for line in chunk:
            if line == "{" and not brush:
                out.append("// brush %d" % n)
                n += 1
            brush.append(line)
            out.append(line)
            if line == "}" and brush and brush.count("{") == brush.count("}"):
                brush = []
    out.append("}")
    for i, e in enumerate(ents, 1):
        out.append("// entity %d" % i)
        out += entity_lines(e)
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")
    return n


def sealing_box(lo, hi, margin, sky):
    """six caulk brushes around the area (a map must be sealed to compile); the ceiling's inside face gets sky"""
    t = 16
    x0, y0, z0 = lo - margin
    x1, y1, z1 = hi + margin
    out = []
    out += box_brush((x0 - t, y0 - t, z0 - t), (x1 + t, y1 + t, z0), CAULK)
    out += box_brush((x0 - t, y0 - t, z1), (x1 + t, y1 + t, z1 + t), CAULK, sky, "bottom")
    out += box_brush((x0 - t, y0 - t, z0), (x0, y1 + t, z1), CAULK, sky, "east")
    out += box_brush((x1, y0 - t, z0), (x1 + t, y1 + t, z1), CAULK, sky, "west")
    out += box_brush((x0, y0 - t, z0), (x1, y0, z1), CAULK, sky, "north")
    out += box_brush((x0, y1, z0), (x1, y1 + t, z1), CAULK, sky, "south")
    return out


def place_props(props_file, prop_dir, offset, name, out):
    """props from cut_area.py's area_models.txt whose .xmodel_export is in prop_dir -> (models, entities, missing)"""
    files = {}
    if prop_dir:
        for d, _, fs in os.walk(prop_dir):
            for f in fs:
                if f.lower().endswith(".xmodel_export"):
                    files.setdefault(os.path.splitext(f)[0].lower(), os.path.join(d, f))
    pdir = os.path.join(out, "model_export", name, "props")
    models, ents, missing = {}, [], collections.Counter()
    for line in open(props_file, encoding="latin-1"):
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        model = parts[0]
        o = np.array([float(x) for x in parts[1:4]]) - offset
        ang = [float(x) for x in parts[4:7]]
        sc = float(parts[7]) if len(parts) > 7 else 1.0
        src = files.get(model.lower())
        if not src:
            missing[model] += 1
            continue
        game = objmesh.sanitize(model, prefix="tzp_")
        if game not in models:
            os.makedirs(pdir, exist_ok=True)
            dst = os.path.join(pdir, game + ".xmodel_export")
            shutil.copyfile(src, dst)
            models[game] = dst
        e = {"classname": "misc_model", "model": game, "origin": fmt(o), "angles": fmt(ang)}
        if abs(sc - 1) > 1e-4:
            e["modelscale"] = "%g" % sc
        ents.append(e)
    return sorted(models.items()), ents, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("obj", help="area.obj from cut_area.py crop")
    ap.add_argument("out")
    ap.add_argument("--name", default="zm_town_test", help="the map's name (lower case, no spaces)")
    ap.add_argument("--longname", default="Town (TranZit test)")
    ap.add_argument("--world", choices=("patches", "models"), default="patches")
    ap.add_argument("--clip", action="store_true", help="add simplified clip-brush collision")
    ap.add_argument("--clip-cell", type=float, default=24.0, help="collision grid in units (bigger = simpler)")
    ap.add_argument("--clip-thickness", type=float, default=8.0)
    ap.add_argument("--flip", action="store_true", help="turn every patch over")
    ap.add_argument("--uv-scale", type=float, default=1024.0, help="texture coordinate factor in patches")
    ap.add_argument("--lm-scale", type=float, default=16.0, help="lightmap coordinate divisor in patches")
    ap.add_argument("--tex-max", type=int, default=512)
    ap.add_argument("--chunk", type=float, default=1024.0, help="models mode: chunk size in units")
    ap.add_argument("--chunk-tris", type=int, default=20000, help="models mode: most triangles in one chunk")
    ap.add_argument("--no-recenter", action="store_true")
    ap.add_argument("--margin", type=float, default=512.0, help="room between the area and the sealing box")
    ap.add_argument("--sky", default=CAULK, help="material for the inside of the sealing box (a sky material)")
    ap.add_argument("--spawn", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="player start in the export's own coordinates (default: picked near the centre)")
    ap.add_argument("--props", help="area_models.txt from cut_area.py crop --models")
    ap.add_argument("--prop-dir", help="folder with the props' .xmodel_export files")
    a = ap.parse_args()

    name = objmesh.sanitize(a.name, prefix="")
    print("reading %s ..." % a.obj)
    mesh = objmesh.read_obj(a.obj)
    if not mesh.ntris:
        sys.exit("no triangles")
    lo, hi = mesh.pos.min(0), mesh.pos.max(0)
    offset = np.zeros(3) if a.no_recenter else np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    offset = np.round(offset)
    spawn_src = np.array(a.spawn) if a.spawn else None
    mesh.pos = mesh.pos - offset
    lo, hi = lo - offset, hi - offset
    if max(abs(lo).max(), abs(hi).max()) + a.margin > 65536:
        print("WARNING: the area reaches past 65536 units from the centre; the compiler may refuse it")
    os.makedirs(a.out, exist_ok=True)
    for d in ("map_source", "source_data", os.path.join("mods", name)):
        os.makedirs(os.path.join(a.out, d), exist_ok=True)

    print("textures ...")
    mats = build_materials(mesh, name, a.out, a.tex_max)
    models, ents = [], []
    world, info = [], []
    if a.world == "patches":
        print("patches ...")
        world, npatch, nquads = world_patches(mesh, mats, a.uv_scale, a.lm_scale, a.flip)
        info.append("world: %d terrain patches (%d of them four-sided, from two triangles) from %d triangles"
                    % (npatch, nquads, mesh.ntris))
    else:
        print("models ...")
        models, ents = world_models(mesh, mats, name, a.out, a.chunk, a.chunk_tris)
        info.append("world: %d rigid models (misc_model) from %d triangles" % (len(models), mesh.ntris))
    if a.clip or a.world == "models":
        print("collision ...")
        clines, nclip = clip_brushes(mesh, a.clip_cell, a.clip_thickness)
        world += clines
        info.append("collision: %d clip brushes (grid %g, %g thick)" % (nclip, a.clip_cell, a.clip_thickness))
    missing_props = collections.Counter()
    if a.props:
        pm, pe, missing_props = place_props(a.props, a.prop_dir, offset, name, a.out)
        models += pm
        ents += pe
        info.append("props: %d placements of %d models; %d placements left out (no .xmodel_export found)"
                    % (len(pe), len(pm), sum(missing_props.values())))

    spawn = (spawn_src - offset) if spawn_src is not None else pick_spawn(mesh)
    ents.insert(0, {"classname": "info_player_start", "origin": fmt(spawn), "angles": "0 0 0"})
    for k, (dx, dy) in enumerate(((48, 0), (-48, 0), (0, 48), (0, -48))):
        ents.insert(1 + k, {"classname": "script_struct", "targetname": "initial_spawn_points",
                            "origin": fmt(spawn + np.array([dx, dy, 0])), "angles": "0 %d 0" % (90 * k)})
    sealed = sealing_box(lo, hi, a.margin, a.sky)
    map_path = os.path.join(a.out, "map_source", name + ".map")
    nb = write_map(map_path, world, sealed, ents)
    write_gdt(os.path.join(a.out, "source_data", name + ".gdt"), a.out, mats, models)
    with open(os.path.join(a.out, "mods", name, "mod.arena"), "w", newline="\r\n") as f:
        f.write('{\n\tmap\t\t"%s"\n\tlongname\t"%s"\n\tgametype\t"zom"\n}\n' % (name, a.longname))

    found = sum(1 for m in mats if not m.get("missing"))
    notes = ["to_bo1.py notes for %s" % name, "source %s" % os.path.abspath(a.obj),
             "moved by %s (subtract this from export coordinates to get map coordinates)" % fmt(offset),
             "map bounds x %.0f .. %.0f, y %.0f .. %.0f, z %.0f .. %.0f" % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]),
             "player start %s" % fmt(spawn)] + info + [
             "map_source/%s.map: %d world brushes and patches, %d entities" % (name, nb, len(ents) + 1),
             "materials %d (%d with their texture, %d with the grey checker)" % (len(mats), found, len(mats) - found),
             "", "material table (game name, surface, alpha test, texture size, source):"]
    for m in mats:
        notes.append("  %-44s %-9s %-5s %-9s %s" % (m["name"], m["surface"], "yes" if m["alpha_test"] else "",
                                                    "%dx%d" % m["size"], m["src"] or "MISSING (" + m["obj"] + ")"))
    if missing_props:
        notes += ["", "props with no .xmodel_export found (export them with Greyhound, then run again):"]
        notes += ["  %s x%d" % kv for kv in missing_props.most_common()]
    notes += ["", "first things to check: compile syntax_test.map first; then this map with BSP only (no lights);",
              "walk it in the PC game (devmap %s) before converting for the Vita." % name]
    open(os.path.join(a.out, name + "_notes.txt"), "w").write("\n".join(notes) + "\n")
    print("\n".join(notes[:12]))
    print("written to %s" % a.out)


if __name__ == "__main__":
    main()
