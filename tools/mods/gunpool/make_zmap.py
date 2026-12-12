import sys
sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/tools'); sys.path.insert(0,'/home/user/bo1-zombies-vita/converter/zonereader')
import zr_runtime, zr_load_gen
for src,dst in [('/tmp/x/cc/cheese_cube/mod.ff','/tmp/w/zmap/cheese.zmap'),('/tmp/x/port/port/mod.ff','/tmp/w/zmap/port.zmap'),('/tmp/x/nt/nuketown/mod.ff','/tmp/w/zmap/nt.zmap')]:
    z=zr_runtime.Zone(open(src,'rb').read(),'mod'); L=zr_runtime.Loader(z); L.load_zone(); z.write_zmap(dst); print(dst)
