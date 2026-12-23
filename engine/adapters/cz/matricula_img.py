# -*- coding: utf-8 -*-
"""Matricula without a browser: list the scans of a book and download a scan. Refuses Matricula since December 2026.

Matricula's terms of use prohibit automated retrieval, so the source is manual only (sources.py, `engine access status
matricula`): any matricula-online.eu address ends the tool with that reason (exit 3), and nothing is sent. Ask the user
for the citation or a screenshot. The code stays in case the terms change.

python -I -X utf8 work/matricula_img.py <book url> info
python -I -X utf8 work/matricula_img.py <book url> <pg> <out.jpg> [preview]
  preview = 1/4 resolution (needs ImageMagick); the Czech alias nahled still works until every known workspace uses the English names.
  pg = the scan number as in the viewer (?pg=N, from 1). The book page holds a "files" array (base64 image addresses
  on hosted-images.matricula-online.eu), and those can be downloaded directly.
"""
import base64, json, re, subprocess, sys, urllib.parse, urllib.request, glob, shutil
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.append(_os.path.normpath(_os.path.join(_HERE, "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name (issue #17)

UA = {"User-Agent": "Mozilla/5.0 (rodokmen)"}   # the rodokmen name stays on purpose, see brake.UA


def book(url):
    t = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8")
    files = json.loads("[" + re.search(r'"files": *\[(.*?)\]', t).group(1) + "]")
    labels = json.loads("[" + re.search(r'"labels": *\[(.*?)\]', t).group(1) + "]")
    return [base64.b64decode(f.split("/")[2] + "==").decode() for f in files], labels


def main():
    url = sys.argv[1].split("?")[0]
    brake.check_banned(urllib.parse.urlsplit(url).hostname, url)
    files, labels = book(url)
    if sys.argv[2] == "info":
        print(len(files), "scans;", labels[0], "...", labels[-1])
        return
    pg = int(sys.argv[2]); out = sys.argv[3]
    data = urllib.request.urlopen(urllib.request.Request(files[pg - 1], headers=UA), timeout=120).read()
    open(out, "wb").write(data)
    if len(sys.argv) > 4:
        m = shutil.which("magick") or sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))[0]
        subprocess.run([m, out, "-resize", "25%", out], check=True)
    print(out, labels[pg - 1], f"link: {url}?pg={pg}")


if __name__ == "__main__":
    main()
