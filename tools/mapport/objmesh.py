"""objmesh.py - shared readers for the map port tools: a Wavefront OBJ/MTL reader that copes with large map exports
(Husky writes the whole map as one OBJ with an MTL and PNG textures) and a reader for the static-model .map that
Husky writes next to it.

No game data is in this repository. These tools only read files you export yourself, on your own PC, from your own
copy of the game, and the results stay on your PC.
"""
import os
import re

import numpy as np


class Mesh:
    """triangles of an OBJ: pos (N, 3) float64, uv (M, 2), nrm (K, 3); tri_v / tri_t / tri_n (T, 3) int32 indices
    into them (-1 where the face had none); tri_m (T,) material index; materials: names; mtl: name -> {key: value}"""

    def __init__(self):
        self.pos = np.zeros((0, 3))
        self.uv = np.zeros((0, 2))
        self.nrm = np.zeros((0, 3))
        self.tri_v = np.zeros((0, 3), np.int32)
        self.tri_t = np.zeros((0, 3), np.int32)
        self.tri_n = np.zeros((0, 3), np.int32)
        self.tri_m = np.zeros(0, np.int32)
        self.materials = []
        self.mtl = {}
        self.mtl_dir = ""

    @property
    def ntris(self):
        return len(self.tri_v)


def _ref(tok, counts):
    """one face corner 'v', 'v/t', 'v//n' or 'v/t/n' -> zero-based (v, t, n), -1 for a missing part; negative OBJ
    indices count back from the end"""
    parts = tok.split("/")
    out = []
    for i in range(3):
        s = parts[i] if i < len(parts) else ""
        if not s:
            out.append(-1)
            continue
        k = int(s)
        out.append(k - 1 if k > 0 else counts[i] + k)
    return out


def read_mtl(path):
    """name -> {lower-case key: rest of the line}"""
    mats = {}
    cur = None
    with open(path, encoding="latin-1") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, rest = line.partition(" ")
            if key == "newmtl":
                cur = rest.strip()
                mats[cur] = {}
            elif cur is not None:
                mats[cur][key.lower()] = rest.strip()
    return mats


def read_obj(path, up="z", progress=None):
    """reads an OBJ (polygons are fanned into triangles). up='y' turns a y-up file into z-up: (x, y, z) -> (x, -z, y)"""
    pos, uv, nrm = [], [], []
    tv, tt, tn, tm = [], [], [], []
    materials = {}
    cur = 0
    mtllib = None
    lines = 0
    with open(path, encoding="latin-1") as f:
        for line in f:
            lines += 1
            if progress and lines % 1000000 == 0:
                progress(lines)
            if len(line) < 2:
                continue
            c0, c1 = line[0], line[1]
            if c0 == "v":
                if c1 == " ":
                    p = line.split()
                    pos.append((float(p[1]), float(p[2]), float(p[3])))
                elif c1 == "t":
                    p = line.split()
                    uv.append((float(p[1]), float(p[2]) if len(p) > 2 else 0.0))
                elif c1 == "n":
                    p = line.split()
                    nrm.append((float(p[1]), float(p[2]), float(p[3])))
            elif c0 == "f" and c1 == " ":
                counts = (len(pos), len(uv), len(nrm))
                refs = [_ref(t, counts) for t in line.split()[1:]]
                for i in range(1, len(refs) - 1):
                    a, b, c = refs[0], refs[i], refs[i + 1]
                    tv.append((a[0], b[0], c[0]))
                    tt.append((a[1], b[1], c[1]))
                    tn.append((a[2], b[2], c[2]))
                    tm.append(cur)
            elif line.startswith("usemtl"):
                name = line[6:].strip()
                if name not in materials:
                    materials[name] = len(materials)
                cur = materials[name]
            elif line.startswith("mtllib"):
                mtllib = line[6:].strip()
    m = Mesh()
    m.pos = np.array(pos, np.float64).reshape(-1, 3)
    m.uv = np.array(uv, np.float64).reshape(-1, 2)
    m.nrm = np.array(nrm, np.float64).reshape(-1, 3)
    if up == "y":
        m.pos = np.stack([m.pos[:, 0], -m.pos[:, 2], m.pos[:, 1]], 1)
        if len(m.nrm):
            m.nrm = np.stack([m.nrm[:, 0], -m.nrm[:, 2], m.nrm[:, 1]], 1)
    m.tri_v = np.array(tv, np.int32).reshape(-1, 3)
    m.tri_t = np.array(tt, np.int32).reshape(-1, 3)
    m.tri_n = np.array(tn, np.int32).reshape(-1, 3)
    m.tri_m = np.array(tm, np.int32)
    m.materials = [None] * len(materials)
    for name, i in materials.items():
        m.materials[i] = name
    if not m.materials:
        m.materials = ["default"]
    base = os.path.dirname(os.path.abspath(path))
    m.mtl_dir = base
    for cand in ([os.path.join(base, mtllib)] if mtllib else []) + [os.path.splitext(path)[0] + ".mtl"]:
        if os.path.isfile(cand):
            m.mtl = read_mtl(cand)
            m.mtl_dir = os.path.dirname(os.path.abspath(cand))
            break
    return m


def face_normals(mesh):
    """unit geometric normal of each triangle (counter-clockwise = front, the OBJ convention) and its area"""
    p = mesh.pos
    a, b, c = p[mesh.tri_v[:, 0]], p[mesh.tri_v[:, 1]], p[mesh.tri_v[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    area = ln * 0.5
    with np.errstate(invalid="ignore", divide="ignore"):
        n = n / ln[:, None]
    n[~np.isfinite(n)] = 0
    return n, area


def subset(mesh, keep):
    """a new Mesh with only the triangles where keep is True; unused vertices, uvs, normals and materials dropped"""
    out = Mesh()
    out.mtl, out.mtl_dir = mesh.mtl, mesh.mtl_dir
    tv, tt, tn, tm = mesh.tri_v[keep], mesh.tri_t[keep], mesh.tri_n[keep], mesh.tri_m[keep]

    def remap(idx, arr):
        used = np.unique(idx[idx >= 0])
        table = -np.ones(len(arr) + 1, np.int64)
        table[used] = np.arange(len(used))
        return table[idx].astype(np.int32), arr[used]
    out.tri_v, out.pos = remap(tv, mesh.pos)
    out.tri_t, out.uv = remap(tt, mesh.uv) if len(mesh.uv) else (tt, mesh.uv)
    out.tri_n, out.nrm = remap(tn, mesh.nrm) if len(mesh.nrm) else (tn, mesh.nrm)
    used_m = np.unique(tm)
    table = np.zeros(len(mesh.materials), np.int32)
    table[used_m] = np.arange(len(used_m))
    out.tri_m = table[tm]
    out.materials = [mesh.materials[i] for i in used_m]
    return out


def write_obj(mesh, path, header=""):
    """writes the mesh as OBJ + MTL (the MTL keeps the source MTL's lines for the materials used)"""
    base = os.path.splitext(os.path.basename(path))[0]
    with open(path, "w") as f:
        if header:
            f.write("# %s\n" % header)
        f.write("mtllib %s.mtl\n" % base)
        np.savetxt(f, mesh.pos, fmt="v %.4f %.4f %.4f")
        if len(mesh.uv):
            np.savetxt(f, mesh.uv, fmt="vt %.6f %.6f")
        if len(mesh.nrm):
            np.savetxt(f, mesh.nrm, fmt="vn %.5f %.5f %.5f")
        order = np.argsort(mesh.tri_m, kind="stable")
        cur = -1
        has_t, has_n = len(mesh.uv) > 0, len(mesh.nrm) > 0
        for i in order:
            if mesh.tri_m[i] != cur:
                cur = mesh.tri_m[i]
                f.write("usemtl %s\n" % mesh.materials[cur])
            refs = []
            for k in range(3):
                v = mesh.tri_v[i, k] + 1
                t = mesh.tri_t[i, k] + 1 if has_t and mesh.tri_t[i, k] >= 0 else 0
                n = mesh.tri_n[i, k] + 1 if has_n and mesh.tri_n[i, k] >= 0 else 0
                refs.append("%d/%s/%s" % (v, t or "", n or "") if (t or n) else "%d" % v)
            f.write("f %s\n" % " ".join(refs))
    with open(os.path.join(os.path.dirname(path) or ".", base + ".mtl"), "w") as f:
        for name in mesh.materials:
            f.write("newmtl %s\n" % name)
            for k, v in mesh.mtl.get(name, {}).items():
                if k.startswith("map_") or k == "bump":
                    v = resolve_path(mesh.mtl_dir, v) or v
                f.write("%s %s\n" % (k, v))
            f.write("\n")


def resolve_path(base, p):
    """an MTL texture path made absolute when the file exists (MTL paths may have options before the file name)"""
    p = p.strip().strip('"')
    cands = [p, p.split()[-1]] if " " in p else [p]
    for c in cands:
        for form in (c, c.replace("\\", os.sep).replace("/", os.sep)):
            full = form if os.path.isabs(form) else os.path.join(base, form)
            if os.path.isfile(full):
                return os.path.abspath(full)
    # not where the MTL says: look for the file name anywhere below the MTL's folder (case does not matter)
    want = re.split(r"[\\/]", cands[-1])[-1].lower()
    if want:
        idx = _file_index(base)
        if want in idx:
            return idx[want]
        stem = os.path.splitext(want)[0]
        for ext in (".png", ".tga", ".dds", ".jpg"):
            if stem + ext in idx:
                return idx[stem + ext]
    return None


_INDEX = {}


def _file_index(base):
    """lower-case file name -> path of every file below base (built once per folder)"""
    if base not in _INDEX:
        idx = {}
        for d, _, fs in os.walk(base):
            for f in fs:
                idx.setdefault(f.lower(), os.path.join(d, f))
        _INDEX[base] = idx
    return _INDEX[base]


# ---- the static-model .map Husky writes next to the OBJ --------------------------------------------------------
_KV = re.compile(r'^\s*"([^"]*)"\s+"([^"]*)"\s*$')


def read_entities(path):
    """every entity of a Radiant-style .map as a dict of its key/value lines (brushes and patches are skipped)"""
    ents = []
    depth = 0
    cur = None
    with open(path, encoding="latin-1") as f:
        for line in f:
            s = line.strip()
            if s.startswith("//") or not s:
                continue
            if s == "{":
                depth += 1
                if depth == 1:
                    cur = {}
                continue
            if s == "}":
                if depth == 1 and cur is not None:
                    ents.append(cur)
                    cur = None
                depth -= 1
                continue
            if depth == 1 and cur is not None:
                m = _KV.match(s)
                if m:
                    cur[m.group(1)] = m.group(2)
    return ents


def vec(s, n=3, default=0.0):
    p = (s or "").split()
    vals = [float(x) for x in p[:n]]
    return tuple(vals + [default] * (n - len(vals)))


def static_models(path, up="z"):
    """the misc_model entities of a .map: [(model, origin (3), angles (3), scale)]"""
    out = []
    for e in read_entities(path):
        if e.get("classname") != "misc_model" or "model" not in e:
            continue
        o = vec(e.get("origin"))
        if up == "y":
            o = (o[0], -o[2], o[1])
        out.append((e["model"], o, vec(e.get("angles")), float(e.get("modelscale", "1") or 1)))
    return out


def sanitize(name, prefix="tz_", maxlen=60):
    """a game-safe asset name: lower case letters, digits and _ only, with a prefix"""
    s = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    s = re.sub(r"_+", "_", s) or "unnamed"
    s = prefix + s
    return s[:maxlen]
