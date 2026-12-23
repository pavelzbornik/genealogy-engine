#!/usr/bin/env python3
"""AHMP (Prague) parish registers: downloads a scan by stitching Zoomify tiles. Works only with the old catalogue katalog.ahmp.cz,
which the archive shuts down on 30 Nov 2026 (after that only the browser works; reference/portaly.md, AHMP).
Usage: ahmp_scan.py XID SCAN OUT.jpg [down] [x0,y0,x1,y1]   (down=0 full resolution, 1 = half...; region as fractions)
ahmp_search.sh prints the volume XID. Permanent link since 12 Dec 2026 (the old permalink?xid=...&scan=... form is flagged as deprecated):
https://digi.ahmp.cz/pragapublica/permalink/<XID>/<SCAN_UUID>; scan UUID cannot be derived from the scan number — read it from
select[name=imageNumber] on the book page in the browser; convert old links with ahmp_links.py.
"""
import glob,shutil,sys,re,math,subprocess,urllib.request,os,tempfile
if len(sys.argv) < 4 or sys.argv[1] in ("-h", "--help"):   # show help instead of crashing
    sys.exit(__doc__.strip())
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
def magick():  # when ImageMagick is missing, exits right away (before downloading) with a clear message
    m=shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))),None) or (os.name!="nt" and shutil.which("convert"))  # IM6 has no magick; on Windows convert.exe is a different program
    if not m: sys.exit("ImageMagick is missing (the magick command). Install it (macOS: brew install imagemagick, Windows: winget install ImageMagick.ImageMagick and restart Claude Code) and run the tool again.")
    return m
MAGICK=magick()
xid,scan,out=sys.argv[1],int(sys.argv[2]),sys.argv[3]
down=int(sys.argv[4]) if len(sys.argv)>4 else 0
reg=[float(v) for v in sys.argv[5].split(',')] if len(sys.argv)>5 else [0,0,1,1]  # x0,y0,x1,y1 fractions
UA={'User-Agent':'Mozilla/5.0 genealogy-research'}
def get(u):
    return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=60).read()
pl=get(f'https://katalog.ahmp.cz/pragapublica/permalink?xid={xid}&scan={scan}').decode('utf-8','replace')
m=re.search(r'zoomifyImgPath = "([^"]+)"',pl)
if not m: sys.exit("The old AHMP catalogue (katalog.ahmp.cz) closed on 30 Nov 2026. Read the Prague parish registers in Claude in Chrome in the new catalogue digi.ahmp.cz/pragapublica, as a screenshot of the zoomed-in record or with cache.py from-chrome (reference/portaly.md, AHMP).")
path=m.group(1)
props=get(path+'/ImageProperties.xml').decode()
W=int(re.search(r'WIDTH="(\d+)"',props).group(1)); H=int(re.search(r'HEIGHT="(\d+)"',props).group(1)); T=int(re.search(r'TILESIZE="(\d+)"',props).group(1))
tiers=[(W,H)]
while tiers[-1][0]>T or tiers[-1][1]>T:
    w,h=tiers[-1]; tiers.append(((w+1)//2,(h+1)//2))
tiers.reverse()
ntiles=[(math.ceil(w/T),math.ceil(h/T)) for w,h in tiers]
z=len(tiers)-1-down
off=sum(a*b for a,b in ntiles[:z])
cols,rows=ntiles[z]
d=tempfile.mkdtemp(prefix='ahmp_')
import atexit,shutil; atexit.register(shutil.rmtree,d,True)   # tiles only temporarily, otherwise they stay in /tmp (#220)
files=[]
tw,th=tiers[z]
xs=range(int(reg[0]*tw)//T, min(cols,math.ceil(reg[2]*tw/T))); ys=range(int(reg[1]*th)//T, min(rows,math.ceil(reg[3]*th/T)))
for y in ys:
    for x in xs:
        idx=off+y*cols+x; g=idx//256
        f=f'{d}/{y:03d}_{x:03d}.jpg'
        open(f,'wb').write(get(f'{path}/TileGroup{g}/{z}-{x}-{y}.jpg')); files.append(f)
rowsf=[]
nc=len(xs)
for i,y in enumerate(ys):
    rf=f'{d}/row{y:03d}.png'; subprocess.run([MAGICK,*files[i*nc:(i+1)*nc],'+append',rf],check=True); rowsf.append(rf)
subprocess.run([MAGICK,*rowsf,'-append','-quality','90',out],check=True)
print(out,tiers[z],'src',path,'book',f'https://digi.ahmp.cz/pragapublica/permalink/{xid}','(scan link: permalink/<book>/<scan_uuid>; get scan UUID from select[name=imageNumber] on the book page in the browser)')
