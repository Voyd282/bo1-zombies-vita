"""stock_names.py <zone dir> <out dir>: every asset (type, name) of the game's zones, one .tsv per zone (zone, type, name)."""
import os, sys, glob
sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/tools'); sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/zonereader')
import zr_runtime, zr_load_gen
TN = "xmodelpieces physpreset physconstraints destructibledef xanim xmodel material techset image sound sound_patch clipmap clipmap_pvs comworld gameworld_sp gameworld_mp map_ents gfxworld lightdef ui_map font menulist menu localize weapon weapondef weapon_variant snddriver_globals fx impact_fx aitype mptype mpbody mphead character xmodelalias rawfile stringtable packindex xglobals ddl glasses emblemset".split()
zd, od = sys.argv[1:3]
for ff in sorted(glob.glob(zd+'/Common/*.ff')+glob.glob(zd+'/English/*.ff')):
    z = zr_runtime.Zone(open(ff,'rb').read(), os.path.basename(ff)[:-3]); L = zr_runtime.Loader(z)
    rows=[]
    def cs(a):
        if not a or a >= 0xFFFFFFFE: return None
        m,o = z.region(a); e = m.find(b'\0',o); return bytes(m[o:e]).decode('latin-1')
    def hook(r,t,var):
        h = z.rd(var+4,'I'); na = z.rd(h+4,'I') if t==23 else z.rd(h,'I')
        rows.append((TN[t], cs(na)))
    try: L.load_zone(hook)
    except Exception as e: print('fail', ff, e); continue
    open(os.path.join(od, os.path.basename(ff)+'.tsv'),'w').write(''.join('z\t%s\t%s\n'%(t,n or '') for t,n in rows))
    print(ff, len(rows), flush=True)
