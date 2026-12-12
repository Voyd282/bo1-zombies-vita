import os, sys
sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/tools'); sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/zonereader')
import zr_runtime, zr_load_gen
TN = "xmodelpieces physpreset physconstraints destructibledef xanim xmodel material techset image sound sound_patch clipmap clipmap_pvs comworld gameworld_sp gameworld_mp map_ents gfxworld lightdef ui_map font menulist menu localize weapon weapondef weapon_variant snddriver_globals fx impact_fx aitype mptype mpbody mphead character xmodelalias rawfile stringtable packindex xglobals ddl glasses emblemset".split()
def run(ff):
    z = zr_runtime.Zone(open(ff,'rb').read(),'mod'); L = zr_runtime.Loader(z)
    def cs(a):
        if not a or a >= 0xFFFFFFFE: return None
        m,o = z.region(a); e = m.find(b'\0',o); return m[o:e].decode('latin-1')
    out=[]
    def hook(r,t,var):
        h = z.rd(var+4,'I'); na = z.rd(h+4,'I') if t==23 else z.rd(h,'I')
        out.append((TN[t], cs(na)))
    L.load_zone(hook)
    return out
if __name__=='__main__':
    for ff in sys.argv[1:]:
        for t,n in run(ff):
            if t=='weapon': print(os.path.basename(ff), n)
