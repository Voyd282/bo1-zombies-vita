import sys, zlib, re, zipfile
ff, iwd = sys.argv[1:3]
raw = zlib.decompressobj().decompress(open(ff,'rb').read()[12:])
strs = set(s.decode('latin-1').lower() for s in re.findall(rb'[A-Za-z0-9_\-\./]{3,}', raw))
pieces=set()
for t in strs:
    for p in re.split(r'[-&~]',t):
        if len(p)>3: pieces.add(p)
strs = strs | pieces
strs = strs | {t[1:] for t in strs} | {t[2:] for t in strs}
z = zipfile.ZipFile(iwd)
names = {n: n.rsplit('/',1)[-1][:-4].lower() for n in z.namelist() if n.endswith('.iwi')}
def core(b):
    b=b.lstrip('~-')
    b=re.split(r'[-&~]',b)[0]
    return b
def hit(b):
    c=core(b)
    cb=re.sub(r'_[a-z]+$','',c)
    return (c in strs) or (cb!=c and ('mtl_' in cb) and (cb in strs or cb[1:] in strs)) or c in strs or c[1:] in strs or ('~'+c) in strs or any(c==x[1:] for x in ()) 
keep = [n for n,b in names.items() if hit(b)]
print(len(keep), 'of', len(names), sum(z.getinfo(n).file_size for n in keep))
if len(sys.argv) > 3:
    o = zipfile.ZipFile(sys.argv[3], 'w', zipfile.ZIP_DEFLATED)
    for n in keep: o.writestr(n, z.read(n))
    o.close()
