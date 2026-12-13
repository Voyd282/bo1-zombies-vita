"""rewrite_zone.py - the zone writer's test on your own converted zones, and a survey of what a map zone holds.

    python -I tools/builder/rewrite_zone.py <zone.ff or folder> [more ...] [--report report.txt] [--out dir]

For each zone (a folder: every .ff in it, e.g. your converted game's zone/ folder):
  1. reads it with the repo's zone reader, noting every pointer and how it was stored;
  2. writes it again with tools/builder/zw.py, with the zone as the only source;
  3. checks that the new stream is the same as the old one, byte for byte. A map zone holds every kind of structure
     the map builder has to write (the world's graphics, collision, AI paths, entities), so a zone that comes out the
     same proves the writer for all of them;
  4. surveys the zone: its assets by type, and for the world assets (gfxworld, clipmap, comworld, gameworldsp,
     mapents) how many bytes each part takes. The map builder is planned from these numbers.

Nothing is written next to your zones. --out: also save each rewritten zone there (the same data, compressed again).
The report (--report, default rewrite_report.txt in the current folder) holds names and sizes only, no game data:
send it back so the next step can be planned from your real maps.
"""
import argparse
import collections
import os
import struct
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "converter", "tools"))
import zw  # noqa: E402
import zr_runtime  # noqa: E402

try:
    from zone_repack import ASSET_NAMES  # noqa: E402
except Exception:  # (a name list only: the numbers do instead)
    ASSET_NAMES = []

WORLD_TYPES = {zw.ASSET_CLIPMAP, zw.ASSET_CLIPMAP_PVS, zw.ASSET_COMWORLD, zw.ASSET_GAMEWORLD_SP, zw.ASSET_MAPENTS, zw.ASSET_GFXWORLD}
NAME_OFF = {"LocalizeEntry": 4}


def type_name(t):
    return ASSET_NAMES[t] if 0 <= t < len(ASSET_NAMES) else "type%d" % t


class SurveyLoader(zw.RecordingLoader):
    """the recording loader, adding up the stream bytes each Load_ function reads, per world asset"""

    def __init__(self, zone):
        super().__init__(zone)
        self.current = None  # (type, index) of the asset being read
        self.parts = collections.defaultdict(lambda: collections.Counter())
        self.calls = collections.defaultdict(lambda: collections.Counter())

    def Load_Stream(self, atStreamStart, ptr, size):
        if atStreamStart and size and self.current is not None:
            fn = sys._getframe(1).f_code.co_name
            self.parts[self.current][fn] += size
            self.calls[self.current][fn] += 1
        super().Load_Stream(atStreamStart, ptr, size)


def survey_and_read(data, name):
    zone = zw.RecordingZone(data, name)
    loader = SurveyLoader(zone)
    count = [0]

    real_xasset = loader.Load_XAsset

    def load_xasset(at):
        t = zone.rd(loader.g["varXAsset"], "i")
        loader.current = (t, count[0]) if t in WORLD_TYPES else None
        count[0] += 1
        real_xasset(at)
        loader.current = None
    loader.Load_XAsset = load_xasset
    loader.load_zone(asset_hook=lambda L, t, var: L.assets.append((t, zone.rd(var + 4, "I"))))
    if zone.pos != len(zone.stream):
        raise zw.BuildError("the zone reader stopped at %d of %d stream bytes" % (zone.pos, len(zone.stream)))
    lst = zw.LIST
    n, arr = zone.rd(lst, "i"), zone.rd(lst + 4, "I")
    strings = [zw.c_string(zone, zone.ptrs[arr + 4 * i]) if zone.ptrs.get(arr + 4 * i) else None for i in range(n)]
    return zone, loader, strings


def asset_name(zone, t, header):
    off = 44 if t == zw.ASSET_IMAGE else NAME_OFF.get(zw.SIZE_TYPE.get(t, ""), 0)
    try:
        return zw.c_string(zone, zone.rd(header + off, "I"))
    except Exception:
        return "?"


def do_zone(path, out_dir, lines):
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    t0 = time.time()
    zone, loader, strings = survey_and_read(data, name)
    t1 = time.time()
    lines.append("== %s: %.1f MB stream, version 0x%x, %d assets, %d script strings (read in %.0f s)" % (
        name, len(zone.stream) / 1048576.0, zone.version, len(loader.assets), len(strings), t1 - t0))
    by_type = collections.Counter(type_name(t) for t, _ in loader.assets)
    lines.append("  assets: " + ", ".join("%s %d" % kv for kv in sorted(by_type.items())))
    for i, (t, header) in enumerate(loader.assets):
        if t in WORLD_TYPES:
            lines.append("  %s '%s'" % (type_name(t), asset_name(zone, t, header)))
            parts = loader.parts.get((t, i), {})
            calls = loader.calls.get((t, i), {})
            for fn, size in sorted(parts.items(), key=lambda kv: -kv[1]):
                lines.append("    %-44s %10d bytes %8d reads" % (fn, size, calls[fn]))

    src = zw.SrcSpace(zone, strings)
    report = {}
    new = zw.write_zone(src, zw.LIST, strings, report=report)
    t2 = time.time()
    old_s, new_s = zw.zone_stream(data), zw.zone_stream(new)
    same = old_s == new_s
    lines.append("  rewrite: %s (%.0f s); pointers inline %d, inserted %d, offsets %d, aliases %d, unshared %d" % (
        "SAME, byte for byte" if same else "DIFFERENT", t2 - t1, report[zw.K_INLINE], report[zw.K_INSERT],
        report[zw.K_OFFSET], report[zw.K_ALIAS], report["unshared"]))
    if not same:
        old_h, new_h = struct.unpack_from("<II7I", old_s), struct.unpack_from("<II7I", new_s)
        if old_h != new_h:
            lines.append("  header: size %d -> %d, external %d -> %d, blocks %s -> %s" % (
                old_h[0], new_h[0], old_h[1], new_h[1], list(old_h[2:]), list(new_h[2:])))
        ob, nb = old_s[36:], new_s[36:]
        if ob != nb:
            at = next((i for i in range(min(len(ob), len(nb))) if ob[i] != nb[i]), min(len(ob), len(nb)))
            where = "the asset list and script strings"
            for pos, t, header in report.get("asset_starts", []):
                if pos > at:
                    break
                where = "%s '%s' (from its byte %d)" % (type_name(t), asset_name(zone, t, header), at - pos)
            lines.append("  first difference after the header at byte %d (lengths %d, %d), in %s" % (
                at, len(ob), len(nb), where))
            lines.append("    old %s" % ob[max(at - 16, 0):at + 32].hex())
            lines.append("    new %s" % nb[max(at - 16, 0):at + 32].hex())
    if out_dir:
        with open(os.path.join(out_dir, name), "wb") as f:
            f.write(new)
    return same


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zones", nargs="+")
    ap.add_argument("--report", default="rewrite_report.txt")
    ap.add_argument("--out")
    args = ap.parse_args()
    paths = []
    for p in args.zones:
        if os.path.isdir(p):
            paths += sorted(os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(".ff"))
        else:
            paths.append(p)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        if any(os.path.abspath(args.out) == os.path.abspath(os.path.dirname(p)) for p in paths):
            sys.exit("--out must not be the folder the zones are in")
    lines = []
    results = {}
    for p in paths:
        print("%s ..." % os.path.basename(p), flush=True)
        try:
            results[p] = do_zone(p, args.out, lines)
        except Exception as e:
            results[p] = None
            lines.append("== %s: FAILED: %s" % (os.path.basename(p), e))
            lines.append("  " + traceback.format_exc().strip().replace("\n", "\n  "))
        print(lines[-1] if results[p] is None else "  %s" % ("same" if results[p] else "DIFFERENT"), flush=True)
    same = sum(1 for v in results.values() if v)
    lines.insert(0, "rewrite_zone.py: %d of %d zones came out the same" % (same, len(results)))
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(lines[0])
    print("report: %s" % os.path.abspath(args.report))
    return 0 if same == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
