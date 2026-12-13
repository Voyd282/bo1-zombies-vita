"""zw.py - write a zone (.ff) with no Mod Tools: the repo's own zone loader (converter/zonereader), driven backwards.

The generated loader (zr_load_gen.py, made from the engine's db_load.cpp) knows every structure's layout and the order
the engine reads them in. Here it runs on an EmitZone: each time the loader would read bytes from a zone's stream, the
bytes come from a source structure instead and are written to a new stream. A pointer goes out the way its source
went in:
  - inline (-1): its structure follows in the stream, where the engine reads it next;
  - insert (-2): the same, and the engine keeps the pointer in a slot of its own, for later references to the asset;
  - offset: a reference to a structure written earlier (the engine turns the encoded block offset into a pointer);
  - alias: a reference to an asset written earlier, through the slot that holds its pointer.
Structures built here have no "source way": their pointers go inline unless the builder says otherwise.

Sources (one address space, SrcSpace):
  - a zone the user converted (their own data, read at build time, never in git): its structures as the loader left
    them, with every pointer the loader set and how (RecordingZone);
  - structures built here (region 10, address 0xA0000000 and up).

Rewriting a zone with itself as the source gives the same stream: rewrite_zone.py checks this on the user's maps.
"""
import bisect
import linecache
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "converter", "zonereader"))
import zr_runtime  # noqa: E402
import zr_load_gen  # noqa: E402,F401  (adds the Load_ functions to zr_runtime.Loader)

INLINE = 0xFFFFFFFF
INSERT = 0xFFFFFFFE
BUILD_REGION = 10
ZONE_VERSION = 473
LIST = (8 << 28) + 64  # the asset list, outside the blocks (zr_runtime.Loader.load_zone)

# asset types (XAssetType, T5 PC)
ASSET_XMODEL = 5
ASSET_MATERIAL = 6
ASSET_TECHSET = 7
ASSET_IMAGE = 8
ASSET_CLIPMAP = 0x0B  # (the maps use this one)
ASSET_CLIPMAP_PVS = 0x0C
ASSET_COMWORLD = 0x0D
ASSET_GAMEWORLD_SP = 0x0E
ASSET_MAPENTS = 0x10
ASSET_GFXWORLD = 0x11
ASSET_RAWFILE = 0x24

SIZE_TYPE = {v: k[len("Load_"):-len("Asset")] for k, v in zr_runtime.Loader.ASSET_SIZES.items()}

# how a pointer was read (and is written)
K_INLINE, K_INSERT, K_OFFSET, K_ALIAS = "inline", "insert", "offset", "alias"


class BuildError(Exception):
    pass


def encode_offset(addr):
    """an address in a block as the zone writes it: ((block << 29) | offset) + 1"""
    r = addr >> 28
    if not 1 <= r <= 7:
        raise BuildError("0x%08x is not in a block" % addr)
    return (((r - 1) << 29) | (addr & 0x0FFFFFFF)) + 1


def decode_offset(value):
    return ((((value - 1) & 0xFFFFFFFF) >> 29) + 1 << 28) | ((value - 1) & 0x1FFFFFFF)


class Spans:
    """address ranges -> (other address, extra). replace: a newer range replaces what it overlaps (reused memory);
    else the first range written over an address keeps it"""

    def __init__(self, replace=True):
        self.keys = []
        self.vals = []  # (start, size, other, extra)
        self.replace = replace

    def add(self, start, size, other, extra=None):
        end = start + size
        i = bisect.bisect_left(self.keys, start)
        if i > 0 and self.vals[i - 1][0] + self.vals[i - 1][1] > start:
            i -= 1
        j = i
        while j < len(self.keys) and self.keys[j] < end:
            j += 1
        if not self.replace:
            if j > i:  # (overlaps an older range: only the parts nobody has yet)
                pos = start
                for s, n, _, _ in self.vals[i:j]:
                    if s > pos:
                        self.add(pos, s - pos, other + (pos - start), extra)
                    pos = max(pos, s + n)
                if pos < end:
                    self.add(pos, end - pos, other + (pos - start), extra)
                return
            self.keys.insert(i, start)
            self.vals.insert(i, (start, size, other, extra))
            return
        keep = []
        for s, n, o, x in self.vals[i:j]:  # (the parts of overlapped ranges outside the new one stay)
            if s < start:
                keep.append((s, start - s, o, x))
            if s + n > end:
                keep.append((end, s + n - end, o + (end - s), x + (end - s) if isinstance(x, int) else x))
        new = sorted(keep + [(start, size, other, extra)])
        self.keys[i:j] = [v[0] for v in new]
        self.vals[i:j] = new

    def find(self, addr, touching=False):
        """(start, size, other, extra) of the range holding addr (touching: or ending right before it), or None"""
        i = bisect.bisect_right(self.keys, addr) - 1
        if i < 0:
            return None
        s, n, o, x = self.vals[i]
        if addr < s + n or (touching and addr == s + n):
            return self.vals[i]
        return None


class RegionSpans:
    """Spans kept per memory region (addresses mostly grow within one: new ranges land at the end of its list)"""

    def __init__(self, replace=True):
        self.replace = replace
        self.by_region = {}

    def add(self, start, size, other, extra=None):
        r = start >> 28
        spans = self.by_region.get(r)
        if spans is None:
            spans = self.by_region[r] = Spans(self.replace)
        spans.add(start, size, other, extra)

    def find(self, addr, touching=False):
        spans = self.by_region.get(addr >> 28)
        if spans is None and touching:
            spans = self.by_region.get((addr - 1) >> 28)
        return spans.find(addr, touching) if spans else None


# ---------------------------------------------------------------------------------------------------- the source zone
class RecordingZone(zr_runtime.Zone):
    """a zone read by the repo's loader, noting every pointer the loader sets: ptrs[field] = target, and how it was
    read: meta[field] = (kind, slot) - slot: an alias's slot, an insert's slot"""

    def __init__(self, data, name):
        super().__init__(data, name)
        self.ptrs = {}
        self.meta = {}
        self.last_insert = None

    def wr(self, addr, code, value):
        if code == "I":
            old = self.rd(addr, "I")
            if old == INLINE:
                self.ptrs[addr] = value & 0xFFFFFFFF
                self.meta[addr] = (K_INLINE, None)
            elif old == INSERT:
                self.ptrs[addr] = value & 0xFFFFFFFF
                self.meta[addr] = (K_INSERT, None)
                self.last_insert = addr
        super().wr(addr, code, value)

    def region(self, addr):
        if addr >> 28 == 1:  # (the temp block grows here: see RecordingLoader.DB_PopStreamPos)
            m, off = self.mem[1], addr & 0x0FFFFFFF
            if off + 64 > len(m):
                m.extend(bytes(max(off + 64 - len(m), len(m))))
            return m, off
        return super().region(addr)

    def load_data(self, addr, size):
        if addr >> 28 == 1 and size > 0:
            m, off = self.region(addr)
            if off + size > len(m):
                m.extend(bytes(off + size - len(m)))
        super().load_data(addr, size)


class RecordingLoader(zr_runtime.Loader):
    """The engine reuses its temp block (block 0): each time the loader leaves it, its position goes back, and the
    next structure overwrites the last (images and their pixels are read there, then copied). The writer reads the
    source after the whole zone is loaded, so here the temp block keeps growing instead and nothing read there is
    lost. engine position = recorded position - temp_shift; block_used holds the engine's own use of each block."""

    def __init__(self, zone):
        super().__init__(zone)
        self.assets = []  # (type, header address after linking)
        self.temp_shift = 0
        self.shift_stack = []
        self.block_used = zone.block_used = [0] * 7

    def DB_PushStreamPos(self, index):
        self.shift_stack.append(self.temp_shift)
        super().DB_PushStreamPos(index)

    def DB_PopStreamPos(self):
        index, pos = self.stackPos.pop()
        shift = self.shift_stack.pop()
        if not self.posIndex:  # (the engine goes back to pos - shift: the recording stays where it is)
            self.temp_shift = self.pos - (pos - shift)
        self.DB_SetStreamIndex(index)

    def DB_AllocStreamPos(self, alignment):
        if self.posIndex == 0 and self.temp_shift:  # (aligned as the engine's position is)
            e = self.pos - self.temp_shift
            self.pos += ((~alignment) & (e + alignment) & 0xFFFFFFFF) - e
            return self.pos
        return super().DB_AllocStreamPos(alignment)

    def DB_IncStreamPos(self, size):
        super().DB_IncStreamPos(size)
        b = self.posIndex
        end = self.pos - (self.temp_shift if b == 0 else 0) - ((b + 1) << 28)
        if end > self.block_used[b]:
            self.block_used[b] = end

    def DB_ConvertOffsetToPointer(self, field):
        super().DB_ConvertOffsetToPointer(field)
        self.z.ptrs[field] = self.z.rd(field, "I")
        self.z.meta[field] = (K_OFFSET, None)

    def DB_ConvertOffsetToAlias(self, field):
        slot = decode_offset(self.z.rd(field, "I"))
        super().DB_ConvertOffsetToAlias(field)
        self.z.ptrs[field] = self.z.rd(field, "I")
        self.z.meta[field] = (K_ALIAS, slot)

    def DB_InsertPointer(self):
        p = super().DB_InsertPointer()
        f = self.z.last_insert
        if f is not None:
            self.z.meta[f] = (K_INSERT, p)
            self.z.last_insert = None
        return p

    def link_asset(self, slot, size):
        z = self.z
        before = z.rd(slot, "I")
        super().link_asset(slot, size)
        after = z.rd(slot, "I")
        if after != before:  # copied into the asset pool: its pointers are the copy's too
            z.ptrs[slot] = after
            for f in range(before, before + size, 4):
                if f in z.ptrs:
                    z.ptrs[after + (f - before)] = z.ptrs[f]
                    z.meta[after + (f - before)] = z.meta[f]


def c_string(zone, addr):
    m, o = zone.region(addr)
    return bytes(m[o:m.index(b"\0", o)]).decode("latin-1")


def read_zone(data, name="zone.ff", strict=True):
    """(zone, [(type, header address)], script strings): a zone read by the repo's loader, every pointer noted.
    strict: the stream must be read to its end"""
    zone = RecordingZone(data, name)
    loader = RecordingLoader(zone)
    loader.load_zone(asset_hook=lambda L, t, var: L.assets.append((t, zone.rd(var + 4, "I"))))
    if strict and zone.pos != len(zone.stream):
        raise BuildError("%s: the zone reader stopped at %d of %d stream bytes" % (name, zone.pos, len(zone.stream)))
    count, arr = zone.rd(LIST, "i"), zone.rd(LIST + 4, "I")
    strings = [c_string(zone, zone.ptrs[arr + 4 * i]) if zone.ptrs.get(arr + 4 * i) else None for i in range(count)]
    return zone, loader.assets, strings


def read_zone_file(path):
    with open(path, "rb") as f:
        return read_zone(f.read(), os.path.basename(path))


# --------------------------------------------------------------------------------------------- one source address space
class SrcSpace:
    """the source zone's memory (regions 1..8) and the structures built here (region 10), with their pointers"""

    def __init__(self, zone=None, script_strings=()):
        self.zone = zone
        self.ptrs = dict(zone.ptrs) if zone else {}
        self.meta = dict(zone.meta) if zone else {}
        self.version = zone.version if zone else ZONE_VERSION
        # the source zone's header: external size, block sizes, and how much of each block its data used
        self.external = struct.unpack_from("<I", zone.stream, 4)[0] if zone else 0
        self.src_blocks = list(struct.unpack_from("<7I", zone.stream, 8)) if zone else None
        self.src_used = list(getattr(zone, "block_used", None) or [0] * 7) if zone else None
        self.build = bytearray(16)  # (offset 0 is never handed out)
        self.zone_strings = list(script_strings)  # the source zone's script string table
        self.build_strings = [None]  # script strings of built structures: index k -> name (0: no string)
        self._keys = None

    # ---- memory
    def region(self, addr):
        if addr >> 28 == BUILD_REGION:
            return self.build, addr & 0x0FFFFFFF
        if self.zone is None:
            raise BuildError("no source zone for address 0x%08x" % addr)
        return self.zone.region(addr)

    def read(self, addr, size):
        m, o = self.region(addr)
        if o + size > len(m):
            raise BuildError("read past a source region at 0x%08x (+%d)" % (addr, size))
        return bytes(m[o:o + size])

    def rd(self, addr, code):
        m, o = self.region(addr)
        return zr_runtime.STRUCTS[code].unpack_from(m, o)[0]

    def wr(self, addr, code, value):
        m, o = self.region(addr)
        zr_runtime.STRUCTS[code].pack_into(m, o, value)

    def string(self, addr):
        m, o = self.region(addr)
        return bytes(m[o:m.index(b"\0", o) + 1])

    def ptr(self, field):
        return self.ptrs.get(field, 0)

    def ptrs_in(self, addr, size):
        if self._keys is None:
            self._keys = sorted(self.ptrs)
        i = bisect.bisect_left(self._keys, addr)
        j = bisect.bisect_left(self._keys, addr + size)
        return self._keys[i:j]

    # ---- building
    def alloc(self, size, align=16):
        off = (len(self.build) + align - 1) & ~(align - 1)
        self.build.extend(bytes(off + size - len(self.build)))
        return (BUILD_REGION << 28) | off

    def put(self, data, align=16):
        addr = self.alloc(len(data), align)
        m, o = self.region(addr)
        m[o:o + len(data)] = data
        return addr

    def cstr(self, text):
        return self.put(text.encode("latin-1") + b"\0", 1)

    def set_ptr(self, field, target, kind=K_INLINE, slot=None):
        """field (a built structure's) points at target (0: no pointer); kind: how it is written (offset: to a
        structure written earlier; alias: slot is the field or insert slot, written earlier, that holds the asset's
        pointer; insert: the engine keeps a slot for it, slot = a name for that slot that later aliases use)"""
        self._keys = None
        if target:
            self.ptrs[field] = target
            self.meta[field] = (kind, slot)
            self.wr(field, "I", target)
        else:
            self.ptrs.pop(field, None)
            self.meta.pop(field, None)
            self.wr(field, "I", 0)

    def copy(self, src, size, align=16):
        """a built copy of a structure (source or built), its pointers with it (all inline from now on)"""
        addr = self.put(self.read(src, size), align)
        for f in self.ptrs_in(src, size):
            self.ptrs[addr + (f - src)] = self.ptrs[f]
            self.meta[addr + (f - src)] = (K_INLINE, None)
        self._keys = None
        return addr

    def script_string(self, field):
        idx = self.rd(field, "H")
        table = self.build_strings if field >> 28 == BUILD_REGION else self.zone_strings
        if idx >= len(table) or (table[idx] is None and idx != 0):
            raise BuildError("script string %d at 0x%08x is not in its table" % (idx, field))
        return table[idx]  # (index 0 with no string: the engine's "no string")

    def set_script_string(self, field, name):
        if name is None:
            self.wr(field, "H", 0)
            return
        if name not in self.build_strings:
            self.build_strings.append(name)
        self.wr(field, "H", self.build_strings.index(name))

    def asset_list(self, assets):
        """a built asset list (16 bytes) for [(type, header address)]: its address"""
        lst = self.alloc(16, 4)
        xassets = self.alloc(8 * max(len(assets), 1), 4)
        for i, (t, header) in enumerate(assets):
            self.wr(xassets + 8 * i, "i", t)
            self.set_ptr(xassets + 8 * i + 4, header)
        self.wr(lst + 8, "i", len(assets))
        self.set_ptr(lst + 12, xassets if assets else 0)
        return lst


# ---------------------------------------------------------------------------------------------- the writing zone
_LINE_KIND = {}


def _line_kind(frame):
    """what the loader line reading a pointer does with it: 'alias' (an asset pointer: -1/-2 or an alias), 'offset'
    (-1 or an offset), 'inline' (always inline)"""
    key = (frame.f_code.co_filename, frame.f_lineno)
    kind = _LINE_KIND.get(key)
    if kind is None:
        text = "".join(linecache.getline(key[0], key[1] + k) for k in range(3))
        if "v_value = " in text:
            kind = K_ALIAS
        elif "(-1))" in text:
            kind = K_OFFSET
        else:
            kind = K_INLINE
        _LINE_KIND[key] = kind
    return kind


class EmitZone(zr_runtime.Zone):
    """a zone whose loader takes its bytes from a SrcSpace and writes them to a new stream"""

    def __init__(self, src, script_order):
        self.version = src.version
        self.name = "built"
        self.stream = b""
        self.pos = 0
        self.mem = [None] + [bytearray() for _ in range(7)] + [bytearray(4096)]
        self.events = []
        self.reads = [[] for _ in range(7)]
        self.read_keys = [[] for _ in range(7)]
        self.unmapped = 0
        self.delayed = []
        self.stack = []
        self.string_ids = {}
        self.src = src
        self.out = bytearray()
        self.pending = {}  # new pointer field -> its source field (the new field holds -1 or -2 until followed)
        self.decided = set()
        self.alloc_src = {}  # new structure address -> its source
        self.last_end = {}  # region -> (end of the last read there, its source's end)
        self.new_side = RegionSpans(replace=True)  # new address ranges -> (source address, stream position)
        self.src_side = RegionSpans(replace=False)  # source address ranges -> new address (never the temp block)
        self.insert_new = {}  # source insert slot (or a built slot name) -> new insert slot
        self.insert_field = None  # the source field whose insert slot comes next
        self.script_index = {}
        self.script_order = []
        for i, n in enumerate(script_order):
            self.script_order.append(n)
            if n is not None and n not in self.script_index:
                self.script_index[n] = i
        self.counts = {K_INLINE: 0, K_INSERT: 0, K_OFFSET: 0, K_ALIAS: 0, "unshared": 0}
        self.asset_starts = []  # (position in the new stream after its header, type, source header address)

    # ---- memory: blocks grow as the loader uses them
    def region(self, addr):
        r = addr >> 28
        if 1 <= r <= 7:
            m, off = self.mem[r], addr & 0x0FFFFFFF
            if off + 64 > len(m):
                m.extend(bytes(max(off + 64 - len(m), len(m))))
            return m, off
        return super().region(addr)

    def block_of(self, addr):
        r = addr >> 28
        if 1 <= r <= 7:
            return r - 1, addr & 0x0FFFFFFF
        return zr_runtime.OUTSIDE, 0

    def note_read(self, block, offset, size, stream):
        pass

    def stream_offset_of(self, addr):
        return 0xFFFFFFFF, 0

    # ---- pointers
    def _put_field(self, addr, value):
        super().wr(addr, "I", value)
        e = self.new_side.find(addr)
        if e is None:
            raise BuildError("pointer field 0x%08x was not written" % addr)
        struct.pack_into("<I", self.out, e[3] + (addr - e[0]), value)

    def _new_of(self, src_addr):
        e = self.src_side.find(src_addr)
        return e[2] + (src_addr - e[0]) if e else None

    def rd(self, addr, code):
        if code == "I" and addr in self.pending and addr not in self.decided:
            self._decide(addr, _line_kind(sys._getframe(1)))
        return super().rd(addr, code)

    def _decide(self, field, line_kind):
        """how the pointer at a new field goes out, now that the loader reads it"""
        self.decided.add(field)
        sf = self.pending[field]
        target = self.src.ptrs[sf]
        kind, slot = self.src.meta.get(sf, (K_INLINE, None))
        if kind == K_OFFSET and line_kind == K_OFFSET:
            new = self._new_of(target)
            if new is not None:
                self._put_field(field, encode_offset(new))
                del self.pending[field]
                self.counts[K_OFFSET] += 1
                return
            self.counts["unshared"] += 1
        elif kind == K_ALIAS and line_kind == K_ALIAS:
            new_slot = self.insert_new.get(slot)
            if new_slot is None and slot is not None and not isinstance(slot, str):
                new_slot = self._new_of(slot)
            if new_slot is not None:
                self._put_field(field, encode_offset(new_slot))
                del self.pending[field]
                self.counts[K_ALIAS] += 1
                return
            self.counts["unshared"] += 1
        elif kind == K_INSERT and line_kind == K_ALIAS:
            self._put_field(field, INSERT)
            self.insert_field = sf
            self.counts[K_INSERT] += 1
            return
        self.counts[K_INLINE] += 1  # (-1, as load_data left it)

    def wr(self, addr, code, value):
        if code == "I" and addr in self.pending:  # the loader put a pointer's structure here: its source is known
            sf = self.pending.pop(addr)
            self.decided.discard(addr)
            self.alloc_src[value & 0xFFFFFFFF] = self.src.ptrs[sf]
        super().wr(addr, code, value)

    def note_insert(self, slot):
        """the engine's slot for the asset pointer just inserted"""
        sf = self.insert_field
        self.insert_field = None
        if sf is not None:
            src_slot = self.src.meta.get(sf, (None, None))[1]
            if src_slot is not None:
                self.insert_new[src_slot] = slot

    def src_of(self, addr):
        s = self.alloc_src.pop(addr, None)  # (once: the temp block hands the same address out again)
        if s is not None:
            return s
        last = self.last_end.get(addr >> 28)
        if last is not None and last[0] == addr:  # (right after the last read in that block: its continuation)
            return last[1]
        e = self.new_side.find(addr, touching=True)  # inside or right after an earlier read
        if e is not None:
            return e[2] + (addr - e[0])
        raise BuildError("no source for the loader's read at 0x%08x" % addr)

    # ---- the stream
    def _record(self, addr, s, size):
        self.new_side.add(addr, size, s, len(self.out))
        self.last_end[addr >> 28] = (addr + size, s + size)
        if addr >> 28 != 1:  # (the temp block is reused: never a target for later references)
            self.src_side.add(s, size, addr)

    def load_data(self, addr, size):
        if size <= 0:
            raise BuildError("write of %d bytes" % size)
        s = self.src_of(addr)
        data = bytearray(self.src.read(s, size))
        if addr >> 28 == 1 and self.pending:  # (temp block reused: pointers noted there before are gone)
            for f in range(addr & ~3, addr + size, 4):
                if self.pending.pop(f, None) is not None:
                    self.decided.discard(f)
        for f in self.src.ptrs_in(s, size):
            off = f - s
            if off + 4 > size:
                raise BuildError("a pointer across a read's end at 0x%08x" % f)
            self.pending[addr + off] = f
            self.decided.discard(addr + off)
            data[off:off + 4] = b"\xff\xff\xff\xff"
        self._record(addr, s, size)
        m, o = self.region(addr)
        m[o:o + size] = data
        self.out += data

    def load_string(self, addr):
        s = self.src_of(addr)
        data = self.src.string(s)
        m, o = self.region(addr)
        m[o:o + len(data)] = data
        self._record(addr, s, len(data))
        self.out += data
        return len(data)


class EmitLoader(zr_runtime.Loader):
    def __init__(self, zone):
        super().__init__(zone)
        self.block_end = [0] * 7

    def init_streams(self, sizes):
        super().init_streams([0] * 7)

    def DB_IncStreamPos(self, size):
        super().DB_IncStreamPos(size)
        end = self.pos - ((self.posIndex + 1) << 28)
        if end > self.block_end[self.posIndex]:
            self.block_end[self.posIndex] = end

    def DB_InsertPointer(self):
        p = super().DB_InsertPointer()
        self.z.note_insert(p)
        return p

    def Load_ScriptStringCustom(self, var):
        z = self.z
        name = z.src.script_string(z.src_of(var))
        if name is None:  # no string: index 0, which the zone's table leaves empty
            if not z.script_order or z.script_order[0] is not None:
                raise BuildError("a field with no script string, but the zone's string table has no empty first entry")
            zr_runtime.Zone.wr(z, var, "H", 0)
            e = z.new_side.find(var)
            struct.pack_into("<H", z.out, e[3] + (var - e[0]), 0)
            return
        if name not in z.script_index:
            z.script_index[name] = len(z.script_order)
            z.script_order.append(name)
        idx = z.script_index[name]
        zr_runtime.Zone.wr(z, var, "H", idx)
        e = z.new_side.find(var)
        struct.pack_into("<H", z.out, e[3] + (var - e[0]), idx)

    def link_asset(self, slot, size):
        pass  # (nothing to register: the writer only lays the bytes out)

    def Load_GfxImageAsset(self, imagePtr):
        pass


def _emit(src, list_addr, script_order):
    """one writing pass: (stream after the header, block sizes, script strings used, pointer counts)"""
    names = 0
    if script_order:
        names = src.alloc(4 * len(script_order), 4)
        for i, n in enumerate(script_order):
            src.set_ptr(names + 4 * i, src.cstr(n) if n is not None else 0)
    lst_src = src.alloc(16, 4)
    src.wr(lst_src, "i", len(script_order))
    src.set_ptr(lst_src + 4, names)
    src.wr(lst_src + 8, "i", src.rd(list_addr + 8, "i"))
    src.set_ptr(lst_src + 12, src.ptr(list_addr + 12), *src.meta.get(list_addr + 12, (K_INLINE, None)))

    z = EmitZone(src, script_order)
    L = EmitLoader(z)
    L.init_streams(None)
    L.g["varXAssetList"] = LIST
    z.alloc_src[LIST] = lst_src
    z.load_data(LIST, 16)
    L.DB_PushStreamPos(4)
    L.g["varScriptStringList"] = LIST
    L.Load_ScriptStringList(0)
    L.DB_PopStreamPos()
    L.DB_PushStreamPos(4)
    count = z.rd(LIST + 8, "i")
    if z.rd(LIST + 12, "I"):
        arr = L.AllocLoad_FxElemVisStateSample()
        z.wr(LIST + 12, "I", arr)
        L.g["varXAsset"] = arr
        L.Load_Stream(1, arr, 8 * count)
        for i in range(count):
            L.g["varXAsset"] = arr + 8 * i
            z.asset_starts.append((len(z.out), z.rd(arr + 8 * i, "i"), src.ptr(src.ptr(lst_src + 12) + 8 * i + 4)))
            L.Load_XAsset(0)
    L.DB_PopStreamPos()
    L.Load_DelayStream()
    if z.pending:
        raise BuildError("%d pointers were never followed by the loader (a count of 0 with a pointer set?)" %
                         len(z.pending))
    counts = dict(z.counts)
    counts["asset_starts"] = z.asset_starts
    return bytes(z.out), list(L.block_end), z.script_order, counts


def write_zone(src, list_addr, first_strings=(None,), report=None):
    """the bytes of a zone holding the asset list at list_addr (a source or built 16-byte XAssetList).
    first_strings: what the zone's script string table starts with (a source zone's whole table, to keep its
    indices, or just its first entry). With a source zone, each block keeps the room the source asked for beyond
    what its data used (as the converter does), and the header keeps its external size."""
    _, _, used, _ = _emit(src, list_addr, list(first_strings))  # the first pass finds the script strings,
    body, blocks, again, counts = _emit(src, list_addr, used)  # the second writes them in front
    if again != used:
        raise BuildError("script strings changed between passes")
    if src.src_blocks:
        blocks = [blocks[b] + max(src.src_blocks[b] - src.src_used[b], 0) for b in range(7)]
    if report is not None:
        report.update(counts)
        report["blocks"] = blocks
    header = struct.pack("<II7I", len(body), src.external, *blocks)
    return b"IWffu100" + struct.pack("<I", src.version) + zlib.compress(header + body, 9)


def zone_stream(data):
    """a zone file's stream after its 12-byte header (the XFile header first)"""
    return zlib.decompress(data[12:])
