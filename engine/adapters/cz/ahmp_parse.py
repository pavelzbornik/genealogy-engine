"""Helper for ahmp_search.sh: prints the volumes from an AHMP catalogue results HTML page (description | parish | XID, number of scans).
Usage: ahmp_parse.py <page.html>"""
import re,sys,html
if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):   # show help instead of crashing
    sys.exit(__doc__.strip())
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
t=open(sys.argv[1],encoding='utf-8').read()
for blk in t.split('class="navigatorLine listArticle')[1:]:
    crumbs=re.findall(r'class="crumb">\s*<a[^>]*>([^<]*)</a>',blk)
    z=re.search(r'Zoomify.action\?xid=(\w+).*?%28(\d+)%29%29&amp;scanIndex=0" title="Zobrazit v plné kvalitě (\d+)',blk)
    lab=re.search(r'rowPg=\d+">(.*?)</a>',blk,re.S)
    l=re.sub(r'<[^>]+>','',lab.group(1)) if lab else '?'
    print(html.unescape(l).strip(),'|',(crumbs[-1][:40] if crumbs else ''),'|',z.groups() if z else '-')
