#!/usr/bin/env python3
"""Kramerius NKP full-text search (API v5). Usage: kramerius.py 'SOLR_QUERY' [rows] [--all|--vse]
e.g. kramerius.py 'text_ocr:"Jan Novák" AND datum_begin:[1860 TO 1920]'
Searches public works (dostupnost:public) by default — private pages return HTTP 403 and trip the rate-limit brake.
--all / --vse: include private works too (for listing only; do not fetch TEXT_OCR for private results)."""
import sys,json,urllib.request,urllib.parse
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__))); import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
if len(sys.argv)<2 or sys.argv[1] in ('-h','--help'): sys.exit(__doc__)
q=sys.argv[1]; rows=next((a for a in sys.argv[2:] if a.isdigit()),'30')
include_all = '--all' in sys.argv[2:] or '--vse' in sys.argv[2:]
p={'q':q+' AND fedora.model:page'+('' if include_all else ' AND dostupnost:public'),'fl':'PID,root_title,root_pid,datum_str,details,dostupnost','rows':rows,'wt':'json','hl':'true','hl.fl':'text_ocr','hl.fragsize':'250'}
u='https://kramerius5.nkp.cz/search/api/v5.0/search?'+urllib.parse.urlencode(p)
d=json.load(urllib.request.urlopen(u,timeout=90))
print('found',d['response']['numFound'])
hl=d.get('highlighting',{})
for x in d['response']['docs']:
    h=' | '.join(hl.get(x['PID'],{}).get('text_ocr',[]))[:400].replace('\n',' ')
    print('-',x.get('datum_str'),'|',str(x.get('root_title'))[:60],'|',x.get('details'),'|',x['PID'],'|',x.get('dostupnost'))
    if h: print('   ',h)
