"""build_pack.py - one GUN POOL pack: a 'mod' for every original map that adds guns from a Vita-converted custom map's
weapon zone to the mystery box, slims the zone (slim_guns.py), keeps only the images the slim zone names, and adds the
stock guns the user asked for to every map's box (and takes the ones she swapped out).

    python -I build_pack.py <pack.json> <out dir>
pack.json: {id, name, desc, src (dir with mod.ff + *_vita_images.iwd), zmap, stock (tsv dir), guns: {base: [kind, cost?]},
            extra_weapons, alias_re, empty_re, wscale, lps, add_stock: [[name, upgrade]], remove_stock: [names]}
Needs MESHOPT_LIB when wscale/lps are used. The models are ripped: the output stays private, never in git.
"""
import json, os, subprocess, sys, glob, shutil, zipfile
here = os.path.dirname(os.path.abspath(__file__))
cfg = json.load(open(sys.argv[1])); out = sys.argv[2]
K = {'pistol': ('ZOMBIE_WEAPON_PYTHON', 1000), 'smg': ('ZOMBIE_WEAPON_MP40', 1000), 'shotgun': ('ZOMBIE_WEAPON_ITHACA', 1500),
     'assault': ('ZOMBIE_WEAPON_COMMANDO', 1500), 'sniper': ('ZOMBIE_WEAPON_DRAGUNOV', 2500), 'mg': ('ZOMBIE_WEAPON_HK21', 2500),
     'launcher': ('ZOMBIE_WEAPON_M72_LAW', 2000), 'burst': ('ZOMBIE_WEAPON_FAMAS', 1200)}
VOX = {'pistol': 'pistol', 'smg': 'smg', 'shotgun': 'shotgun', 'assault': 'assault', 'sniper': 'sniper', 'mg': 'mg', 'launcher': 'launcher', 'burst': 'burstrifle'}
pid = cfg['id']; mod = os.path.join(out, 'mods', pid); os.makedirs(os.path.join(mod, 'maps', pid), exist_ok=True)
guns = cfg['guns']
env = dict(os.environ)
for k in ('wscale', 'lps', 'wmode'):
    if cfg.get(k): env[{'wscale': 'WSCALE', 'lps': 'LPS', 'wmode': 'WMODE'}[k]] = str(cfg[k])
ff = os.path.join(mod, 'mod.ff'); rep = os.path.join(out, pid + '_slim_report.txt')
if cfg.get('prebuilt'):
    # an already slimmed zone (the NUKETOWN GUNS slim build): copied as it is, with its animtrees / wonder weapon scripts
    pb = cfg['prebuilt']
    shutil.copy(os.path.join(pb, 'mod.ff'), ff)
    shutil.copy(glob.glob(os.path.join(pb, '*_vita_images.iwd'))[0], os.path.join(mod, pid + '_vita_images.iwd'))
    for rel in cfg.get('prebuilt_files', []):
        os.makedirs(os.path.dirname(os.path.join(mod, rel)), exist_ok=True)
        shutil.copy(os.path.join(pb, rel), os.path.join(mod, rel))
else:
    subprocess.check_call([sys.executable, '-I', os.path.join(here, 'slim_guns.py'), os.path.join(cfg['src'], 'mod.ff'), cfg['zmap'], cfg['stock'],
                           ff, rep, ','.join(guns), cfg['alias_re'], ','.join(cfg.get('extra_weapons', [])), cfg['empty_re']], env=env)
    img = glob.glob(os.path.join(cfg['src'], '*_vita_images.iwd'))[0]
    subprocess.check_call([sys.executable, '-I', os.path.join(here, 'select_images.py'), ff, img, os.path.join(mod, pid + '_vita_images.iwd')])
# ---- scripts
lines = []
for g, spec in guns.items():
    kind = spec[0]; hint, cost = K[kind]; cost = spec[1] if len(spec) > 1 else cost
    lines.append('\tadd_gun( "%s_zm", "%s_upgraded_zm", &"%s", %d, "%s" );' % (g, g, hint, cost, VOX[kind]))
inc = ['\tinclude_weapon( "%s" );\n\tinclude_weapon( "%s", false );' % (a, b) for a, b in cfg.get('add_stock', [])]
rem = ['\tremove_from_box( "%s" );' % n for n in cfg.get('remove_stock', [])]
extra = cfg.get('extra_gsc', '')
gsc = '''// %(name)s - not part of the original game (GUN POOL). Adds %(n)d guns from a custom map's weapon zone (this mod's mod.ff)
// to the mystery box of every original map, adds stock guns that the map's box lacks and takes out the ones swapped out.
// Runs from _zombiemode_ffotd::main_start: the map's include_weapon calls are done, maps\\_zombiemode_weapons::init() is not.

#include maps\\_utility;
#include common_scripts\\utility;
#include maps\\_zombiemode_utility;

main_start()
{
	if ( is_true( level.%(id)s_on ) )
	{
		return;
	}
%(guns)s
	// stock guns every map's box should have (stock names, from common_zombie: loaded on every map)
%(inc)s
	// stock guns swapped out for the guns above
%(rem)s
%(extra)s
	level.%(id)s_on = true;
	LogPrint( "%(name)s: %(n)d guns added to the mystery box\\n" );
}

main_end()
{
%(main_end)s}

add_gun( name, upgrade, hint, cost, vox )
{
	include_weapon( name );
	include_weapon( upgrade, false );
	maps\\_zombiemode_weapons::add_zombie_weapon( name, upgrade, hint, cost, vox, "", undefined );
}

remove_from_box( name )
{
	if ( IsDefined( level.zombie_include_weapons ) && IsDefined( level.zombie_include_weapons[name] ) )
	{
		level.zombie_include_weapons[name] = false;
	}
}
''' % dict(name=cfg['name'], id=pid, n=len(guns), guns='\n'.join(lines), inc='\n'.join(inc), rem='\n'.join(rem), extra=extra, main_end=cfg.get('main_end', ''))
open(os.path.join(mod, 'maps', pid, '_%s.gsc' % pid), 'w', newline='\r\n').write(gsc)
open(os.path.join(mod, 'maps', pid, '_hooks.gsc'), 'w', newline='\r\n').write('''// %(name)s - registers the pack for the modifier stack
register()
{
	maps\\_modstack::add( "_zombiemode_ffotd::main_start", maps\\%(id)s\\_%(id)s::main_start );
	maps\\_modstack::add( "_zombiemode_ffotd::main_end", maps\\%(id)s\\_%(id)s::main_end );
}
''' % dict(name=cfg['name'], id=pid))
ffotd = open(os.path.join(here, 'ffotd_template.gsc'), encoding='latin-1', newline='').read().replace('@ID@', pid).replace('@NAME@', cfg['name'])
open(os.path.join(mod, 'maps', '_zombiemode_ffotd.gsc'), 'w', encoding='latin-1', newline='').write(ffotd)
open(os.path.join(mod, 'vita_mod.txt'), 'w', newline='\n').write('type mod\nname %s\nauthor %s\ndescription %s\nmaps original\n' % (cfg['name'], cfg['author'], cfg['desc']))
print('built', mod, os.path.getsize(ff), os.path.getsize(os.path.join(mod, pid + '_vita_images.iwd')))
