"""world_dump.py - a closer look at a converted map's world (graphics, collision, AI paths), for planning built maps.

    py -3 -I tools\\builder\\world_dump.py C:\\path\\to\\bo1zombies\\zone\\zombie_cod5_prototype.ff --out world_dump.txt

For each world asset (gfxworld, clipmap, gameworld_sp, comworld, map_ents) it writes the structure's header word by
word, marking which words are pointers and which are the counts of the arrays they point to (both found in the
repo's own loader, converter/zonereader/zr_load_gen.py), then the first records of each array, and the start of the
map's entity string. Only numbers and names from your own converted zone go into the file; nothing is changed.
"""
import argparse
import os
import re
import struct
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zw  # noqa: E402
import zr_load_gen  # noqa: E402  (zw put converter/zonereader on the path)

WORLD = {zw.ASSET_CLIPMAP: "Load_clipMap_t", zw.ASSET_CLIPMAP_PVS: "Load_clipMap_t",
         zw.ASSET_COMWORLD: "Load_ComWorld", zw.ASSET_GAMEWORLD_SP: "Load_GameWorldSp",
         zw.ASSET_MAPENTS: "Load_MapEnts", zw.ASSET_GFXWORLD: "Load_GfxWorld"}

with open(zr_load_gen.__file__) as _f:
    _SRC = _f.read()
_FUNCS = {}
for _m in re.finditer(r"^def (\w+)\(self[^\n]*\n(.*?)(?=^def |\Z)", _SRC, re.S | re.M):
    _FUNCS[_m.group(1)] = _m.group(2)

RE_SIZE = re.compile(r"self\.Load_Stream\(v_atStreamStart, g\['(\w+)'\], (\d+)\)")
RE_ELEM = re.compile(r"self\.Load_Stream\(v_atStreamStart, g\['\w+'\], \((\d+) \* v_count\)\)")
RE_PTR = re.compile(r"z\.wr\(\(*g\['(\w+)'\] \+ (\d+)\)(?: \+ \((\d+)\) \* 4\))?\)*, 'I', ")
RE_ARR = re.compile(r"self\.(Load_\w+)\(\(1 if 1 else 0\), (.+)\)\s*$")
RE_ONE = re.compile(r"self\.(Load_\w+)\(\(1 if 1 else 0\)\)\s*$")
RE_SUB = re.compile(r"g\['(\w+)'\] = \(\(\(g\['(\w+)'\] \+ (\d+)\)\) & 0xFFFFFFFF\)")
RE_SUBCALL = re.compile(r"self\.(Load_\w+)\(\(1 if 0 else 0\)\)")


def struct_size(fn):
    m = RE_SIZE.search(_FUNCS.get(fn, ""))
    return int(m.group(2)) if m else None


def elem_size(fn):
    body = _FUNCS.get(fn, "")
    m = RE_ELEM.search(body)
    if m:
        return int(m.group(1))
    m = RE_SIZE.search(body)
    return int(m.group(2)) if m else None


def layout(fn, var=None, base=0, depth=0, bases=None):
    """[(offset, kind, info)] for a struct loader: kind 'ptr' (info: array loader, count expression) or 'sub'
    (info: loader name); bases: struct variable name -> its offset in the asset (for the count expressions)"""
    body = _FUNCS.get(fn, "")
    if var is None:
        m = RE_SIZE.search(body)
        var = m.group(1) if m else None
    if bases is None:
        bases = {}
    bases[var] = base
    out = []
    lines = body.split("\n")
    for i, line in enumerate(lines):
        m = RE_PTR.search(line)
        if m and m.group(1) == var:
            off = int(m.group(2)) + (4 * int(m.group(3)) if m.group(3) else 0)
            for nxt in lines[i + 1:i + 4]:
                a = RE_ARR.search(nxt)
                if a:
                    out.append((base + off, "ptr", (a.group(1), a.group(2))))
                    break
                o = RE_ONE.search(nxt)
                if o:
                    out.append((base + off, "ptr", (o.group(1), "1")))
                    break
            continue
        m = RE_SUB.search(line)
        if m and m.group(2) == var and depth < 3:
            for nxt in lines[i + 1:i + 3]:
                c = RE_SUBCALL.search(nxt)
                if c and c.group(1) != "Load_XString":
                    out.append((base + int(m.group(3)), "sub", c.group(1)))
                    out += layout(c.group(1), m.group(1), base + int(m.group(3)), depth + 1, bases)
                    break
    return out


def count_of(zone, expr, gvars):
    env = {"z": zone, "g": gvars, "cvi": getattr(zr_load_gen, "cvi", int), "cvI": getattr(zr_load_gen, "cvI", int)}
    try:
        return int(eval(expr, env))
    except Exception:
        return None


def count_offsets(expr, bases):
    return ([bases.get(v, 0) + int(n) for v, n in re.findall(r"g\['(\w+)'\] \+ (\d+)\)", expr)] +
            [bases.get(v, 0) for v in re.findall(r"z\.rd\(g\['(\w+)'\], ", expr)])


def words(data):
    rows = []
    for o in range(0, len(data) - len(data) % 4, 4):
        u = struct.unpack_from("<I", data, o)[0]
        f = struct.unpack_from("<f", data, o)[0]
        fs = ("%.6g" % f) if 1e-6 < abs(f) < 1e9 else ""
        rows.append((o, u, struct.unpack_from("<i", data, o)[0], fs))
    return rows


def dump_asset(zone, t, header, lines, records):
    fn = WORLD[t]
    size = struct_size(fn) or 64
    name = "?"
    try:
        name = zw.c_string(zone, zone.rd(header, "I"))
    except Exception:
        pass
    lines.append("== %s '%s': %d bytes at 0x%08x" % (fn[5:], name, size, header))
    bases = {}
    lay = layout(fn, bases=bases)
    gvars = {v: header + o for v, o in bases.items()}
    notes = {}
    for off, kind, info in lay:
        if kind == "sub":
            notes.setdefault(off, []).append("start of %s" % info[5:])
            continue
        arr, expr = info
        cnt = count_of(zone, expr, gvars)
        notes.setdefault(off, []).append("pointer to %s, %s records" % (arr[5:], cnt if cnt is not None else "?"))
        for co in count_offsets(expr, bases):
            notes.setdefault(co, []).append("count for %s" % arr[5:])
    data = zw.SrcSpace(zone).read(header, size)
    for o, u, i, fs in words(data):
        lines.append("  +%-4d 0x%08x %11d %-12s %s" % (o, u, i, fs, "; ".join(notes.get(o, []))))
    for off, kind, info in lay:
        if kind != "ptr":
            continue
        arr, expr = info
        cnt = count_of(zone, expr, gvars)
        ptr = zone.rd(header + off, "I")
        esz = elem_size(arr) or struct_size(arr)
        lines.append("  -- +%d %s: %s records of %s bytes at 0x%08x" % (off, arr[5:], cnt, esz, ptr))
        if not ptr or not cnt or not esz:
            continue
        for k in range(min(cnt, records)):
            try:
                rec = zw.SrcSpace(zone).read(ptr + k * esz, min(esz, 64))
            except Exception as e:
                lines.append("     [%d] unreadable: %s" % (k, e))
                break
            lines.append("     [%d] %s" % (k, " ".join(
                "%d%s" % (i, "(%s)" % fs if fs else "") for _, _, i, fs in words(rec))))
    if fn == "Load_MapEnts":
        try:
            text = zw.c_string(zone, zone.rd(header + 4, "I"))
            lines.append("  entity string (first 300 lines):")
            lines += ["    " + l for l in text.split("\n")[:300]]
        except Exception as e:
            lines.append("  entity string unreadable: %s" % e)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zone")
    ap.add_argument("--out", default="world_dump.txt")
    ap.add_argument("--records", type=int, default=3)
    args = ap.parse_args()
    zone, assets, strings = zw.read_zone_file(args.zone)
    lines = ["world_dump.py: %s, %d assets" % (os.path.basename(args.zone), len(assets))]
    for t, header in assets:
        if t not in WORLD:
            continue
        try:
            dump_asset(zone, t, header, lines, args.records)
            if t in (zw.ASSET_CLIPMAP, zw.ASSET_CLIPMAP_PVS):
                me_ptr = zone.rd(header + 172, "I")  # (clipMap_t's map entities: Load_clipMap_t, varMapEntsPtr)
                if me_ptr and not any(tt == zw.ASSET_MAPENTS for tt, _ in assets):
                    dump_asset(zone, zw.ASSET_MAPENTS, me_ptr, lines, args.records)
        except Exception:
            lines.append("  FAILED on this asset:\n  " + traceback.format_exc().strip().replace("\n", "\n  "))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote %s (%d lines)" % (args.out, len(lines)))


if __name__ == "__main__":
    main()
