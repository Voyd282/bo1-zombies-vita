"""t6_export.py - export a map, or gun models, from Black Ops 2 Zombies while it runs (in place of Husky).

    py -3 t6_export.py check                       finds the game and its asset tables, writes nothing
    py -3 t6_export.py map  C:\\port\\export          the loaded map: <map>.obj + .mtl, <map>.map (props), <map>_images.txt
    py -3 t6_export.py guns C:\\port\\guns            lists the loaded gun models in guns_list.txt
    py -3 t6_export.py guns C:\\port\\guns --export t6_wpn_smg_mp5_view ...   or --all: each as OBJ + MTL + skin JSON

Start Black Ops 2 Zombies from Steam and load the map in a SOLO game (never online). For guns, the models that are
loaded are the ones on the map and in your hands, so pick up or buy the guns you want first.

Why: Husky looks for the game's asset tables at fixed addresses of the 2013 game, and the 2026 Steam update moved
them. This script finds them itself every time, by what they hold, so a game update doesn't break it. It only reads
the game's memory (it never writes to it) and works on any build whose asset layout is unchanged.

The map export writes the same kind of files cut_area.py reads: an OBJ in game units (z up), its MTL with the
colour texture of each material as _images/<name>.png, and a .map with the static models (props) as misc_model
entities. Textures themselves are not exported yet: <map>_images.txt lists every image with its size and where its
data is stored, for the texture step.

Everything this writes comes from your own copy of the game and stays on your PC: don't share it. Send only the small
reports (check output, guns_list.txt, the summary lines) when you want help.

Needs Windows and Python 3.8+ (no other packages).
"""
import argparse
import json
import math
import os
import re
import struct
import sys

PROCESS = "t6zm.exe"
# asset types (the order of the game's asset pool table)
T_XMODEL, T_MATERIAL, T_IMAGE, T_GFXWORLD = 5, 6, 8, 17
POOL_COUNT = 61  # asset types in the table
XMODEL_SIZE = 248  # bytes of one XModel in the model pool
COLOR_MAP_HASH = 0xA0AB1041  # the hash of the texture name "colorMap"
SEMANTIC = {2: "color", 5: "normal", 8: "specular", 10: "occlusion"}


class ReadError(Exception):
    pass


# ---------------------------------------------------------------- reading the game's memory
class Memory:
    """read-only view of a process; read(addr, size) -> bytes"""

    def read(self, addr, size):
        raise NotImplementedError

    def u32(self, addr):
        return struct.unpack("<I", self.read(addr, 4))[0]

    def u16(self, addr):
        return struct.unpack("<H", self.read(addr, 2))[0]

    def u8(self, addr):
        return self.read(addr, 1)[0]

    def f32(self, addr, n=1):
        v = struct.unpack("<%df" % n, self.read(addr, 4 * n))
        return v if n > 1 else v[0]

    def cstr(self, addr, limit=256):
        if not addr:
            return None
        try:
            raw = self.read(addr, limit)
        except ReadError:
            try:
                raw = self.read(addr, 64)
            except ReadError:
                return None
        end = raw.find(b"\0")
        if end < 0:
            return None
        try:
            return raw[:end].decode("ascii")
        except UnicodeDecodeError:
            return None

    def read_big(self, addr, size, chunk=1 << 20):
        """a large range; pages that can't be read come back as zeros"""
        out = bytearray()
        pos = 0
        while pos < size:
            n = min(chunk, size - pos)
            try:
                out += self.read(addr + pos, n)
            except ReadError:
                for p in range(0, n, 4096):
                    m = min(4096, n - p)
                    try:
                        out += self.read(addr + pos + p, m)
                    except ReadError:
                        out += bytes(m)
            pos += n
        return bytes(out)


class WinProcess(Memory):
    def __init__(self, exe=PROCESS):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32 = k32

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        class MODULEENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
                        ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
                        ("modBaseSize", wintypes.DWORD), ("hModule", ctypes.c_void_p),
                        ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260)]

        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                          ctypes.POINTER(ctypes.c_size_t)]
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        self.pid = None
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() == exe.lower():
                self.pid = pe.th32ProcessID
                break
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
        k32.CloseHandle(snap)
        if self.pid is None:
            raise SystemExit("%s is not running: start Black Ops 2 Zombies from Steam and load a map (solo)" % exe)
        self.base, self.size = 0x400000, None
        snap = k32.CreateToolhelp32Snapshot(0x8 | 0x10, self.pid)
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(me)
        if k32.Module32FirstW(snap, ctypes.byref(me)):
            self.base, self.size = me.modBaseAddr, me.modBaseSize
        k32.CloseHandle(snap)
        self.h = k32.OpenProcess(0x10 | 0x400, False, self.pid)
        if not self.h:
            raise SystemExit("could not open %s for reading (Windows error %d); try running this from a command "
                             "prompt started as administrator" % (exe, ctypes.get_last_error()))

    def read(self, addr, size):
        buf = self.ct.create_string_buffer(size)
        got = self.ct.c_size_t(0)
        if not self.k32.ReadProcessMemory(self.h, self.ct.c_void_p(addr), buf, size, self.ct.byref(got)) \
                or got.value != size:
            raise ReadError("can't read %d bytes at 0x%x" % (size, addr))
        return buf.raw


# ---------------------------------------------------------------- finding the asset pool table
def sections(mem, base):
    """the module's PE sections from memory: [(name, start, size)]"""
    pe = mem.u32(base + 0x3C)
    if mem.read(base + pe, 4) != b"PE\0\0":
        raise SystemExit("no PE header at 0x%x" % base)
    n = mem.u16(base + pe + 6)
    opt = mem.u16(base + pe + 20)
    image_size = mem.u32(base + pe + 24 + 56)
    out = []
    for i in range(n):
        s = base + pe + 24 + opt + 40 * i
        name = mem.read(s, 8).rstrip(b"\0").decode("ascii", "replace")
        vsize, va = struct.unpack("<2I", mem.read(s + 8, 8))
        out.append((name, base + va, vsize))
    return out, image_size


def plausible_name(s, prefix=None):
    return bool(s) and 2 <= len(s) <= 200 and re.fullmatch(r"[\w\-./*$&#@!~,()+ ]+", s) is not None and \
        (prefix is None or s.startswith(prefix))


def find_pools(mem, base, log=print, verbose=False):
    """the address of the asset pool table: a run of pointers into the game's own memory where entry 5 (models)
    holds a model with a sensible name and entry 17 (the map) holds a map named maps/..."""
    secs, image_size = sections(mem, base)
    lo, hi = base, base + image_size
    data = [s for s in secs if s[0] == ".data"]
    if not data:
        raise SystemExit("no .data section in the game's module")
    _, dstart, dsize = data[0]
    log("reading the game's data section: %.1f MB at 0x%x ..." % (dsize / 1048576.0, dstart))
    raw = mem.read_big(dstart, dsize)
    n = len(raw) // 4
    words = struct.unpack("<%dI" % n, raw[:4 * n])
    found = []
    inr = bytearray(1 if lo <= w < hi else 0 for w in words)
    for cand in range(n - 24):
        if not (inr[cand + T_XMODEL] and inr[cand + T_GFXWORLD]) or sum(inr[cand:cand + 24]) < 20:
            continue
        P5, P17 = words[cand + T_XMODEL], words[cand + T_GFXWORLD]
        try:
            model = mem.cstr(mem.u32(P5 + 4))
            gfx = mem.cstr(mem.u32(P17))
        except ReadError:
            continue
        if verbose and (model or gfx):
            log("  candidate 0x%x: model '%s', map '%s'" % (dstart + 4 * cand, model, gfx))
        if plausible_name(model) and plausible_name(gfx, "maps/") and gfx.endswith(".d3dbsp"):
            found.append((dstart + 4 * cand, model, gfx))
    if not found:
        raise SystemExit("didn't find the asset table. Is a map loaded (not the main menu)? If it still fails, send "
                         "me the output of: py -3 t6_export.py check --verbose")
    # several assets of a map share its name (collision, game world, entities, graphics), so a table read a few
    # entries off can pass the name test: keep the one whose entry 17 really is the graphics world
    scored = []
    for addr, model, gfx in found:
        k = (addr - dstart) // 4
        table = words[k:k + POOL_COUNT]
        ok, why = gfx_world_ok(mem, table[T_GFXWORLD])
        sizes = pool_sizes(mem, addr)
        scored.append((ok, addr, model, gfx, table, sizes, why))
        if verbose or len(found) > 1:
            log("  candidate 0x%x: map world %s%s" % (addr, "looks right" if ok else "no (%s)" % why,
                                                    ", pool sizes found" if sizes else ""))
    good = [x for x in scored if x[0]]
    if not good:
        raise SystemExit("found %d tables named after the map, but none holds the map's graphics the way this "
                         "script expects: the layout may have changed. Send me this whole output." % len(found))
    _, addr, model, gfx, table, sizes, _ = good[0]
    log("asset table at 0x%x (Husky's 2013 address was 0xd41240); first model '%s', map '%s'" % (addr, model, gfx))
    return addr, table, sizes


def gfx_world_ok(mem, g):
    try:
        name, base = mem.cstr(mem.u32(g)), mem.cstr(mem.u32(g + 4))
        surfs, vcount, vsize = mem.u32(g + 16), mem.u32(g + 0x1A8), mem.u32(g + 0x1AC)
        icount = mem.u32(g + 0x1C4)
    except ReadError as e:
        return False, str(e)
    if not (plausible_name(name, "maps/") and plausible_name(base)):
        return False, "names %r %r" % (name, base)
    if not (0 < surfs < 1000000 and 0 < vcount < 20000000 and 0 < icount < 200000000):
        return False, "counts %d surfaces, %d vertices, %d indices" % (surfs, vcount, icount)
    # The buffer can be a little larger than 36 bytes per vertex (padding
    # between surfaces: TranZit has 5132 spare bytes), never smaller.
    if not (36 * vcount <= vsize <= 2 * 36 * vcount):
        return False, "vertex buffer %d bytes for %d vertices" % (vsize, vcount)
    return True, ""


def pool_sizes(mem, addr):
    """the pool size table, 0x3c0 bytes before the pool table in both the 2013 and 2026 games; None if not there"""
    try:
        sizes = struct.unpack("<%dI" % POOL_COUNT, mem.read(addr - 0x3C0, 4 * POOL_COUNT))
    except ReadError:
        return None
    if sizes[T_GFXWORLD] == 1 and 16 <= sizes[T_XMODEL] <= 20000 and 16 <= sizes[T_MATERIAL] <= 50000:
        return sizes
    return None


# ---------------------------------------------------------------- shared decoders
def half(h):
    return struct.unpack("<e", struct.pack("<H", h))[0]


def unpack_normal(v):
    """10:10:10 packed unit vector, as the game stores normals"""
    out = []
    for s in (0, 10, 20):
        x = (v >> s) & 0x3FF
        i = (x - 2 * (x & 0x200) + 0x40400000) & 0xFFFFFFFF
        out.append((struct.unpack("<f", struct.pack("<I", i))[0] - 3.0) * 8208.0312)
    ln = math.sqrt(sum(c * c for c in out)) or 1.0
    return tuple(c / ln for c in out)


def clean(name):
    base = os.path.basename(name.replace("*", "").replace("(", "").replace(")", "")).lstrip("~-$")
    return re.sub(r"[^\w\-.]", "_", base) or "x"


def read_material(mem, addr, cache):
    """(clean name, {role: image name}, [image addresses])"""
    if addr in cache:
        return cache[addr]
    name = mem.cstr(mem.u32(addr)) or "material_%x" % addr
    count = mem.u8(addr + 0x54)
    table = mem.u32(addr + 0x60)
    maps, images = {}, []
    for i in range(count):
        e = table + 16 * i
        nh, semantic, img = mem.u32(e), mem.u8(e + 7), mem.u32(e + 12)
        if not img:
            continue
        iname = mem.cstr(mem.u32(img + 0x48))
        if not iname:
            continue
        images.append(img)
        role = "color" if nh == COLOR_MAP_HASH else SEMANTIC.get(semantic, "map%d" % semantic)
        if role == "color" and "color" in maps and nh != COLOR_MAP_HASH:
            role = "color%d" % i
        maps.setdefault(role, iname)
    cache[addr] = (clean(name), maps, images)
    return cache[addr]


def image_info(mem, img):
    """name, size and where its pixels are (for the texture step)"""
    w, h, depth = mem.u16(img + 20), mem.u16(img + 22), mem.u16(img + 24)
    levels, streaming = mem.u8(img + 26), mem.u8(img + 27)
    base_size = mem.u32(img + 28)
    part_hash, pw, ph = mem.u32(img + 40), mem.u16(img + 44), mem.u16(img + 46)
    p_off, p_size = mem.u32(img + 48), mem.u32(img + 52) & 0x0FFFFFFF
    parts = mem.u8(img + 60)
    return dict(name=mem.cstr(mem.u32(img + 0x48)), hash="%08x" % mem.u32(img + 0x4C), width=w, height=h,
                depth=depth, levels=levels, streaming=streaming, base_size=base_size, map_type=mem.u8(img + 4),
                semantic=mem.u8(img + 5), parts=parts, part_hash="%08x" % part_hash, part_size=p_size,
                part_width=pw, part_height=ph, part_offset=p_off)


def write_mtl(path, mats):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# t6_export.py: colour textures as _images/<name>.png; other maps as comments\n")
        for name, maps in mats:
            f.write("\nnewmtl %s\n" % name)
            for role, img in sorted(maps.items()):
                if role != "color":
                    f.write("# %s %s\n" % (role, img))
            if "color" in maps:
                f.write("map_Kd _images/%s.png\n" % maps["color"])


def angles_from_axis(ax):
    """pitch yaw roll in degrees from forward/left/up rows, the .map convention"""
    f, l, u = ax[0:3], ax[3:6], ax[6:9]
    yaw = math.degrees(math.atan2(f[1], f[0]))
    pitch = math.degrees(math.atan2(-f[2], math.hypot(f[0], f[1])))
    roll = math.degrees(math.atan2(l[2], u[2]))
    return tuple(0.0 if abs(a) < 5e-5 else a for a in (pitch, yaw, roll))


# ---------------------------------------------------------------- the map
def export_map(mem, pools, out, log=print):
    g = pools[T_GFXWORLD]
    name, base_name = mem.cstr(mem.u32(g)), mem.cstr(mem.u32(g + 4))
    surf_count = mem.u32(g + 16)
    vcount, vsize, vptr = mem.u32(g + 0x1A8), mem.u32(g + 0x1AC), mem.u32(g + 0x1B0)
    icount, iptr = mem.u32(g + 0x1C4), mem.u32(g + 0x1C8)
    smodel_count = mem.u32(g + 0x310)
    surfs_ptr, smodels_ptr = mem.u32(g + 0x368), mem.u32(g + 0x36C)
    log("map %s (%s): %d surfaces, %d vertices (%.1f MB), %d indices, %d static models" % (
        name, base_name, surf_count, vcount, vsize / 1048576.0, icount, smodel_count))
    if not (0 < surf_count < 1000000 and 0 < vcount < 50000000 and 36 * vcount <= vsize * 2 and 0 < icount):
        raise SystemExit("the map's numbers don't look right: the game's map layout may have changed. Send me the "
                         "line above.")
    stem = clean(base_name or name).replace(".d3dbsp", "")
    os.makedirs(out, exist_ok=True)
    log("reading vertices and indices ...")
    vbuf = mem.read_big(vptr, vsize)
    ibuf = mem.read_big(iptr, 2 * icount)
    sbuf = mem.read_big(surfs_ptr, 80 * surf_count)
    mcache, mats, by_mat = {}, {}, {}
    for s in range(surf_count):
        rec = sbuf[80 * s:80 * s + 80]
        off0 = struct.unpack_from("<i", rec, 0x0C)[0]
        nv, nt = struct.unpack_from("<2H", rec, 0x28)
        base_index, mat = struct.unpack_from("<iI", rec, 0x2C)
        if not nt or not mat:
            continue
        mname, maps, _imgs = read_material(mem, mat, mcache)
        mats[mname] = maps
        by_mat.setdefault(mname, []).append((off0, nt, base_index))
    obj_path = os.path.join(out, stem + ".obj")
    nverts = ntris = skipped = 0
    with open(obj_path, "w", encoding="utf-8") as f:
        f.write("# t6_export.py: %s, game units, z up\nmtllib %s.mtl\n" % (name, stem))
        for mname, parts in by_mat.items():
            f.write("usemtl %s\n" % mname)
            for off0, nt, base_index in parts:
                idx = struct.unpack_from("<%dH" % (3 * nt), ibuf, 2 * base_index)
                local = {}
                lines, faces = [], []
                for t in range(nt):
                    a, b, c = idx[3 * t:3 * t + 3]
                    if a == b or b == c or a == c:
                        skipped += 1
                        continue
                    face = []
                    for v in (a, c, b):  # (the game winds the other way round)
                        if v not in local:
                            o = off0 + 36 * v
                            if o + 36 > len(vbuf):
                                break
                            x, y, z = struct.unpack_from("<3f", vbuf, o)
                            uu, vv = struct.unpack_from("<2H", vbuf, o + 20)
                            n = unpack_normal(struct.unpack_from("<I", vbuf, o + 24)[0])
                            local[v] = len(local)
                            lines.append("v %.4f %.4f %.4f\nvt %.6f %.6f\nvn %.4f %.4f %.4f\n" % (
                                x, y, z, half(uu), 1.0 - half(vv), n[0], n[1], n[2]))
                        face.append(nverts + local[v] + 1)
                    if len(face) == 3:
                        faces.append("f %d/%d/%d %d/%d/%d %d/%d/%d\n" % tuple(i for i in face for _ in range(3)))
                f.writelines(lines)
                f.writelines(faces)
                nverts += len(local)
                ntris += len(faces)
    write_mtl(os.path.join(out, stem + ".mtl"), sorted(mats.items()))
    # static models
    mbuf = mem.read_big(smodels_ptr, 156 * smodel_count) if smodel_count else b""
    ents = []
    names = {}
    for i in range(smodel_count):
        rec = mbuf[156 * i:156 * i + 156]
        origin = struct.unpack_from("<3f", rec, 4)
        axis = struct.unpack_from("<9f", rec, 16)
        scale = struct.unpack_from("<f", rec, 52)[0]
        mp = struct.unpack_from("<I", rec, 56)[0]
        if mp not in names:
            names[mp] = mem.cstr(mem.u32(mp)) if mp else None
        if names[mp]:
            ents.append((names[mp], origin, angles_from_axis(axis), scale))
    with open(os.path.join(out, stem + ".map"), "w", encoding="utf-8") as f:
        f.write('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n')
        for i, (m, o, a, s) in enumerate(ents):
            f.write('// entity %d\n{\n"classname" "misc_model"\n"model" "%s"\n"origin" "%.4f %.4f %.4f"\n'
                    '"angles" "%.4f %.4f %.4f"\n"modelscale" "%g"\n}\n' % (i + 1, m, o[0], o[1], o[2], a[0], a[1],
                                                                          a[2], s))
    # images
    imgs = {}
    for _n, _maps, ilist in mcache.values():
        for img in ilist:
            imgs.setdefault(img, None)
    with open(os.path.join(out, stem + "_images.txt"), "w", encoding="utf-8") as f:
        f.write("# name width height levels streaming base_size map_type semantic hash parts part_hash part_size "
                "part_offset\n")
        for img in imgs:
            try:
                d = image_info(mem, img)
            except ReadError:
                continue
            f.write("%(name)s %(width)d %(height)d %(levels)d %(streaming)d %(base_size)d %(map_type)d %(semantic)d "
                    "%(hash)s %(parts)d %(part_hash)s %(part_size)d %(part_offset)d\n" % d)
    log("wrote %s: %d triangles (%d degenerate skipped), %d vertices, %d materials, %d props, %d images listed" % (
        obj_path, ntris, skipped, nverts, len(mats), len(ents), len(imgs)))
    return dict(obj=obj_path, tris=ntris, verts=nverts, materials=len(mats), props=len(ents), images=len(imgs))


# ---------------------------------------------------------------- the models (guns)
def model_pool(mem, pools, sizes=None):
    """[(address, name)] of the loaded models: the pool's size from the size table, or else up to the next pool"""
    start = pools[T_XMODEL]
    above = [p for p in pools if p > start]
    end = min(above) if above else start + 4 + XMODEL_SIZE * 4000
    count = min((end - start - 4) // XMODEL_SIZE, 20000)
    if sizes:
        count = sizes[T_XMODEL]
        end = start + 4 + XMODEL_SIZE * count
    raw = mem.read_big(start + 4, XMODEL_SIZE * count)
    out = []
    for i in range(count):
        first = struct.unpack_from("<I", raw, XMODEL_SIZE * i)[0]
        if not first or start <= first < end:  # empty, or a free slot (points to the next free slot)
            continue
        name = mem.cstr(first)
        if plausible_name(name):
            out.append((start + 4 + XMODEL_SIZE * i, name))
    return out


def export_model(mem, addr, out, log=print):
    name = mem.cstr(mem.u32(addr))
    nbones, nroot, nsurfs = mem.u8(addr + 4), mem.u8(addr + 5), mem.u8(addr + 6)
    surfs, mats = mem.u32(addr + 32), mem.u32(addr + 36)
    lod_surfs, lod_first = mem.u16(addr + 44), mem.u16(addr + 46)
    if not lod_surfs:
        lod_surfs, lod_first = nsurfs, 0
    stem = clean(name)
    mcache = {}
    mtl = []
    skin = dict(model=name, bones=nbones, root_bones=nroot, bone_name_ids=[], parents=[], base_pose=[],
                surfaces=[], note="bone ids are the game's script string numbers (names not resolved yet); "
                                  "vertex bone numbers and weights are unverified")
    if nbones:
        try:
            skin["bone_name_ids"] = list(struct.unpack("<%dH" % nbones, mem.read(mem.u32(addr + 8), 2 * nbones)))
            np_ = nbones - nroot
            if np_ > 0:
                skin["parents"] = list(mem.read(mem.u32(addr + 12), np_))
            bm = mem.read(mem.u32(addr + 28), 32 * nbones)
            skin["base_pose"] = [dict(quat=struct.unpack_from("<4f", bm, 32 * b),
                                      trans=struct.unpack_from("<3f", bm, 32 * b + 16)) for b in range(nbones)]
        except ReadError:
            pass
    nverts = ntris = 0
    with open(os.path.join(out, stem + ".obj"), "w", encoding="utf-8") as f:
        f.write("# t6_export.py: %s, LOD 0, game units\nmtllib %s.mtl\n" % (name, stem))
        for s in range(lod_first, lod_first + lod_surfs):
            sa = surfs + 80 * s
            vlists = mem.u8(sa + 1)
            vc, tc = mem.u16(sa + 4), mem.u16(sa + 6)
            tri_p, verts_p = mem.u32(sa + 12), mem.u32(sa + 32)
            blend_counts = struct.unpack("<4h", mem.read(sa + 16, 8))
            blend_p, vlist_p = mem.u32(sa + 24), mem.u32(sa + 40)
            mname, maps, _ = read_material(mem, mem.u32(mats + 4 * s), mcache)
            mtl.append((mname, maps))
            vb = mem.read(verts_p, 32 * vc)
            tb = struct.unpack("<%dH" % (3 * tc), mem.read(tri_p, 6 * tc))
            f.write("o %s_%d\nusemtl %s\n" % (stem, s, mname))
            for v in range(vc):
                x, y, z = struct.unpack_from("<3f", vb, 32 * v)
                uu, vv = struct.unpack_from("<2H", vb, 32 * v + 20)
                n = unpack_normal(struct.unpack_from("<I", vb, 32 * v + 24)[0])
                f.write("v %.5f %.5f %.5f\nvt %.6f %.6f\nvn %.4f %.4f %.4f\n" % (x, y, z, half(uu), 1 - half(vv),
                                                                                   *n))
            for t in range(tc):
                a, b, c = (nverts + tb[3 * t + k] + 1 for k in (0, 2, 1))
                f.write("f %d/%d/%d %d/%d/%d %d/%d/%d\n" % (a, a, a, b, b, b, c, c, c))
            # which bone moves each vertex
            weights = []
            if vlists and vlist_p:
                for r in range(vlists):
                    bo, cnt = struct.unpack("<2H", mem.read(vlist_p + 12 * r, 4))
                    weights += [[[bo // 64, 1.0]]] * cnt
            elif blend_p:
                words = struct.unpack("<%dH" % (sum((1, 3, 5, 7)[k] * max(blend_counts[k], 0) for k in range(4))),
                                      mem.read(blend_p, 2 * sum((1, 3, 5, 7)[k] * max(blend_counts[k], 0)
                                                                for k in range(4))))
                p = 0
                for k in range(4):
                    for _ in range(max(blend_counts[k], 0)):
                        w = words[p:p + 1 + 2 * k]
                        p += 1 + 2 * k
                        inf = [[w[0] // 64, 1.0]]
                        for j in range(k):
                            wt = w[2 + 2 * j] / 65536.0
                            inf.append([w[1 + 2 * j] // 64, wt])
                            inf[0][1] -= wt
                        weights.append(inf)
            skin["surfaces"].append(dict(material=mname, vertices=vc, triangles=tc, vertex_bones=weights))
            nverts += vc
            ntris += tc
    write_mtl(os.path.join(out, stem + ".mtl"), mtl)
    with open(os.path.join(out, stem + "_skin.json"), "w", encoding="utf-8") as f:
        json.dump(skin, f)
    images = sorted({i for m in mcache.values() for i in m[1].values()})
    log("  %s: %d surfaces, %d triangles, %d vertices, %d bones, textures %s" % (
        name, lod_surfs, ntris, nverts, nbones, ", ".join(images)))
    return dict(name=name, tris=ntris, verts=nverts, bones=nbones, images=images)


GUN_RE = re.compile(r"(wpn|weapon|_view|viewmodel|_world)", re.I)


def main(argv=None, mem=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--verbose", action="store_true")
    m = sub.add_parser("map")
    m.add_argument("out")
    g = sub.add_parser("guns")
    g.add_argument("out")
    g.add_argument("--export", nargs="*", default=[], help="model names to export (from guns_list.txt)")
    g.add_argument("--all", action="store_true", help="export every model in guns_list.txt")
    g.add_argument("--every-model", action="store_true", help="list every loaded model, not only gun-like names")
    a = ap.parse_args(argv)
    if mem is None:
        if os.name != "nt":
            raise SystemExit("this runs on Windows, next to the running game")
        mem = WinProcess()
    print("game: %s, module at 0x%x" % (PROCESS, getattr(mem, "base", 0x400000)))
    addr, pools, sizes = find_pools(mem, getattr(mem, "base", 0x400000), verbose=getattr(a, "verbose", False))
    if a.cmd == "check":
        models = model_pool(mem, pools, sizes)
        print("pool sizes: %s" % ("models %d, materials %d, images %d" % (sizes[T_XMODEL], sizes[T_MATERIAL],
              sizes[T_IMAGE]) if sizes else "not found (the model list is bounded another way)"))
        print("models loaded: %d (gun-like names: %d)" % (len(models), sum(bool(GUN_RE.search(n)) for _, n in models)))
        g_ = pools[T_GFXWORLD]
        print("map vertices %d, indices %d, surfaces %d, static models %d" % (
            mem.u32(g_ + 0x1A8), mem.u32(g_ + 0x1C4), mem.u32(g_ + 16), mem.u32(g_ + 0x310)))
        return 0
    if a.cmd == "map":
        export_map(mem, pools, a.out)
        return 0
    os.makedirs(a.out, exist_ok=True)
    models = model_pool(mem, pools, sizes)
    listed = [(p, n) for p, n in models if a.every_model or GUN_RE.search(n)]
    with open(os.path.join(a.out, "guns_list.txt"), "w", encoding="utf-8") as f:
        f.write("# loaded models%s: name bones surfaces\n" % ("" if a.every_model else " with gun-like names"))
        for p, n in sorted(listed, key=lambda x: x[1]):
            f.write("%s %d %d\n" % (n, mem.u8(p + 4), mem.u8(p + 6)))
    print("listed %d models in %s" % (len(listed), os.path.join(a.out, "guns_list.txt")))
    want = [x for x in listed] if a.all else [x for x in models if x[1] in set(a.export)]
    missing = set(a.export) - {n for _, n in want}
    if missing:
        print("not loaded right now: " + ", ".join(sorted(missing)))
    for p, n in want:
        try:
            export_model(mem, p, a.out)
        except ReadError as e:
            print("  %s: skipped (%s)" % (n, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
