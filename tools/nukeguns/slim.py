"""slim.py - the NUKETOWN GUNS mod.ff cut down to the guns: every asset the kept weapons (and the wonder weapon
scripts) do not need is left out, kept assets whose names collide with the game's own get a '~' (so they no longer
replace the original), and the sound bank's sounds for things other than the guns are silenced and their aliases
renamed.
    python -I slim.py <mod.ff> <mod.zmap> <stock asset tsv dir> <out.ff> <report.txt>
"""
import os, re, struct, sys, zlib, glob
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'converter', 'tools')); sys.path.insert(0, os.path.join(HERE, '..', '..', 'converter', 'zonereader'))
import zone_repack as zrp
import zr_runtime, zr_load_gen  # noqa

FF, ZMAP, STOCK, OUT, REPORT = sys.argv[1:6]
TN = "xmodelpieces physpreset physconstraints destructibledef xanim xmodel material techset image sound sound_patch clipmap clipmap_pvs comworld gameworld_sp gameworld_mp map_ents gfxworld lightdef ui_map font menulist menu localize weapon weapondef weapon_variant snddriver_globals fx impact_fx aitype mptype mpbody mphead character xmodelalias rawfile stringtable packindex xglobals ddl glasses emblemset".split()

GUNS = "coltanaconda deserteagle glock pp2000 tmp miniuzi p90 ump45 vector aa12 m1014 spas12 model1887 striker acr fal fn2000 m4 scarh tar21 cheytac m14ebr m240 mg4 rpd steyr slowgun".split()
KEEP_WEAPONS = set()
for g in GUNS:
    KEEP_WEAPONS |= {g + '_zm', g + '_upgraded_zm', g + 'lh_zm', g + 'lh_upgraded_zm'}
KEEP_WEAPONS |= {'microwavegundw_zm', 'microwavegundw_upgraded_zm', 'microwavegunlh_zm', 'microwavegunlh_upgraded_zm',
                 'microwavegun_zm', 'microwavegun_upgraded_zm'}
KEEP_FX = {'microwavegun/fx_sizzle_mist', 'microwavegun/fx_zombie_shock', 'microwavegun/fx_zombie_shock_eyes',
           'slowgun/slowgun_splash'}
KEEP_SOUND = {'nuketown_sounds.all'}
SCRIPT_ANIMS = None  # (set below: the anims the kept scripts name)
# sound aliases kept: the guns' (weap_*, reload foley fly_mgun_*), the wonder weapon scripts' and their loop end
ALIAS_KEEP = re.compile(r'^(weap_|fly_mgun_|zapgun_|cherry_explode$|fly_crossbow_explode$|ww_lp_end$)')

# ---- the zone: assets (type, name, name's stream offset), alias lists (name, id offset, name offset, sounds)
assets, lists = [], []
cur = [None]
z = zr_runtime.Zone(open(FF, 'rb').read(), 'mod')
L = zr_runtime.Loader(z)
def cs(a):
    if not a or a >= 0xFFFFFFFE: return None
    m, o = z.region(a); e = m.find(b'\0', o); return m[o:e].decode('latin-1')
orig_list = zr_load_gen.Load_snd_alias_list_t
def hook_list(self, a):
    v = self.g['varsnd_alias_list_t']
    cur[0] = []
    orig_list(self, a)
    na = z.rd(v, 'I')
    lists.append((cs(na), z.stream_offset_of(v)[0], z.stream_offset_of(na)[0], cur[0]))
    cur[0] = None
zr_runtime.Loader.Load_snd_alias_list_t = hook_list
orig_mark = zr_runtime.Loader.DB_ZoneMap_MarkBegin
def hook_mark(self, mark, ptr):
    if mark == 4 and cur[0] is not None:
        cur[0].append(z.stream_offset_of(ptr)[0])
    return orig_mark(self, mark, ptr)
zr_runtime.Loader.DB_ZoneMap_MarkBegin = hook_mark
def hook(r, t, var):
    h = z.rd(var + 4, 'I')
    na = z.rd(h + 4, 'I') if t == 23 else z.rd(h, 'I')
    assets.append((TN[t], cs(na), z.stream_offset_of(na)[0] if na else None))
L.load_zone(hook)

stock = set()
for f in glob.glob(os.path.join(STOCK, '*.tsv')):
    for l in open(f):
        p = l.rstrip('\n').split('\t')
        if p[2] and not p[2].startswith(','):
            stock.add((p[1], p[2].lower()))

head, stream, trailer = zrp.read_ff(FF)
zone, events = zrp.read_zmap(ZMAP)
starts = [i for i, e in enumerate(events) if e[0] == zrp.ZM_ASSET]
assert len(starts) == len(assets)
count = len(assets)

def wanted(i):
    t, n, _ = assets[i]
    n = (n or '').lower()
    if t == 'weapon': return n in KEEP_WEAPONS
    if t == 'fx': return n in KEEP_FX
    if t == 'sound': return n in KEEP_SOUND
    if t == 'xanim': return n in SCRIPT_ANIMS and ('xanim', n) not in stock
    return False

# the anims the kept scripts and animtree name
import re as _re
SCRIPT_ANIMS = set()
_md = os.environ.get('NUKEGUNS_MOD_DIR')
if _md:
    for _root, _d, _fs in os.walk(_md):
        for _f in _fs:
            if _f.endswith(('.gsc', '.atr')):
                SCRIPT_ANIMS |= set(_re.findall(r'[a-z0-9_]+', open(os.path.join(_root, _f), encoding='latin-1').read().lower()))
keep = {i for i in range(count) if wanted(i)}
GUN_ANIMS_DONE = False
list_read = next(e for e in events[:starts[0]] if e[0] == zrp.ZM_READ and e[5] == 8 * count)
_li = events.index(list_read)
list_inc = next(e for e in events[_li + 1:] if e[0] == zrp.ZM_INC)

# ---- sound bank: aliases to remove, their sounds silenced (unless a kept alias shares the sound)
kept_snd, drop_snd, drop_alias = set(), set(), []
for name, so, no, snds in lists:
    collide = False  # (stock aliases of that name: computed below from the stock zones' banks)
    if ALIAS_KEEP.match(name):
        kept_snd.update(snds)
    else:
        drop_alias.append((name, so, no)); drop_snd.update(snds)
drop_snd -= kept_snd
def h65599(s):
    h = 5381
    for c in s.encode('latin-1'): h = (h * 65599 + c) & 0xFFFFFFFF
    return h

def silent(a):
    frames, rate, ch, fmt = zrp.snd_header(stream, a)
    return (bytes(zrp.ADPCM_BLOCK * ch), zrp.ADPCM_FRAMES, rate, None)

class SlimReplay(zrp.Replay):
    def convertible(self, a):
        return a in drop_snd

while True:
    drop_from = {starts[i] + 1: i for i in range(count) if i not in keep}
    new_list, pieces = bytearray(), []
    for i in range(count):
        if i in keep:
            pieces.append((8 * i, 8 * i + 8, len(new_list)))
            new_list += stream[list_read[4] + 8 * i:list_read[4] + 8 * i + 8]
    rp = SlimReplay(stream, events, set(), convert=frozenset([zrp.SND_FORMAT_MSADPCM]),
                    sound_results={a: silent(a) for a in drop_snd})
    rp.drop_from = drop_from
    rp.read_replace[list_read[4]] = (bytes(new_list), pieces)
    rp.run()
    slots = set()
    for e in rp.errors:
        m = re.match(r'offset 0x([0-9a-f]+) \(block (\d) 0x([0-9a-f]+)\) points at no loaded data', e)
        if m and int(m.group(2)) == list_inc[1] and 0 <= int(m.group(3), 16) - list_inc[3] < 8 * count:
            slots.add((int(m.group(3), 16) - list_inc[3]) // 8)
    if slots - keep:
        keep |= slots
        continue
    if rp.asset_unsafe - keep:
        keep |= rp.asset_unsafe
        continue
    if not GUN_ANIMS_DONE:
        # A weapon names its animations by string (idle, ADS up/down/fire, reflex ADS...), not by pointer: the
        # first version kept only those a kept asset pointed at, and left out e.g. viewmodel_p90_ADS_up/_down/_fire
        # (the F2000, Desert Eagle and P90 then stood in their bind pose, huge, in front of the camera).
        # Every anim that starts with the gun prefix of a kept '<gun prefix>idle' anim is kept as well.
        GUN_ANIMS_DONE = True
        prefixes = {assets[i][1].lower()[:-len('idle')] for i in keep
                    if assets[i][0] == 'xanim' and assets[i][1].lower().startswith('viewmodel_') and assets[i][1].lower().endswith('_idle')}
        more = {i for i in range(count) if assets[i][0] == 'xanim' and i not in keep
                and ('xanim', assets[i][1].lower()) not in stock and any(assets[i][1].lower().startswith(p) for p in prefixes)}
        print('guns prefixes %d, anims added %d' % (len(prefixes), len(more)))
        if more:
            keep |= more
            continue
    break

# kept only because a kept asset points into them (shared strings): their geometry is left out
import model_lowpoly
EMPTY_RE = re.compile(r'^(vehicle_|bo3_|t6_wpn_zmb_perk_bottle_|c_zom_player|p6_zm_vending)')
model_lowpoly.EMPTY_MODELS = frozenset(assets[i][1].lower() for i in keep if assets[i][0] == 'xmodel' and EMPTY_RE.match(assets[i][1]))
mkeep, cache = set(), {}
while True:
    models = model_lowpoly.plan(stream, events, False, False, frozenset(mkeep), cache)
    rp = SlimReplay(stream, events, set(), convert=frozenset([zrp.SND_FORMAT_MSADPCM]),
                    sound_results={a: silent(a) for a in drop_snd}, models=models)
    rp.drop_from = drop_from
    rp.read_replace[list_read[4]] = (bytes(new_list), pieces)
    rp.patches.update(models.alias_patches)
    rp.run()
    if not rp.model_unsafe or rp.model_unsafe <= mkeep:
        break
    mkeep |= rp.model_unsafe
print('emptied models: %d of %d' % (models.emptied_models, len(model_lowpoly.EMPTY_MODELS)))
renamed = []
for i in sorted(keep):
    t, n, no = assets[i]
    if n and not n.startswith(',') and (t, n.lower()) in stock:
        if no is None or stream[no:no + len(n)].decode('latin-1') != n:
            sys.exit('name of %s %s not found in the stream' % (t, n))
        rp.patches[no] = b'~'
        renamed.append((t, n))
rp.patches[36 + 8] = struct.pack('<i', len(keep))
for name, so, no in drop_alias:
    rp.patches[no] = b'~'
    rp.patches[so + 4] = struct.pack('<I', h65599('~' + name[1:]))
if rp.errors:
    sys.exit('\n'.join(rp.errors[:20]))
new_stream, blocks, new_blocks = rp.build()
with open(OUT, 'wb') as f:
    f.write(head); f.write(zlib.compress(new_stream, 9)); f.write(trailer)
with open(REPORT, 'w') as f:
    f.write('assets %d -> %d\n' % (count, len(keep)))
    f.write('blocks %s -> %s\n' % (blocks, new_blocks))
    f.write('stream %d -> %d\n' % (len(stream), len(new_stream)))
    f.write('sounds silenced %d of %d, aliases removed %d of %d\n' % (len(drop_snd), len(drop_snd | kept_snd), len(drop_alias), len(lists)))
    from collections import Counter
    f.write('kept by type: %s\n' % dict(Counter(assets[i][0] for i in keep)))
    f.write('dropped by type: %s\n' % dict(Counter(assets[i][0] for i in range(count) if i not in keep)))
    f.write('renamed (collide with the game\'s own):\n' + ''.join('  %s %s\n' % r for r in renamed))
    f.write('kept:\n' + ''.join('  %s %s\n' % assets[i][:2] for i in sorted(keep)))
    f.write('dropped:\n' + ''.join('  %s %s\n' % assets[i][:2] for i in range(count) if i not in keep))
    f.write('aliases removed:\n' + ''.join('  %s\n' % a[0] for a in drop_alias))
zrp.report(zone, rp, blocks, new_blocks, len(stream), len(new_stream))
