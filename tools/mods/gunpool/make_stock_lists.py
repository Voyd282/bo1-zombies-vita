import sys, os, glob
sys.path.insert(0,'/tmp/w')
import lw, zr_runtime
G='/tmp/x/game/bo1zombies/zone/'
for f in glob.glob(G+'Common/*.ff')+glob.glob(G+'English/*.ff'):
    b=os.path.basename(f)
    if 'patch' in b: continue
    try: out=lw.run(f)
    except Exception as e: print("skip",b); continue
    with open('/tmp/w/stock/%s.tsv'%b,'w') as o:
        for t,n in out: o.write('%s\t%s\t%s\n'%(b,t,(n or '').lower()))
print('ok')
