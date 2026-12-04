# -*- coding: utf-8 -*-
"""Matricula bez prohlížeče: seznam snímků knihy a stažení snímku.

python -I -X utf8 pracovni/matricula_img.py <url knihy> info
python -I -X utf8 pracovni/matricula_img.py <url knihy> <pg> <out.jpg> [nahled]
  pg = pořadí snímku jako v prohlížeči (?pg=N, od 1). Stránka knihy obsahuje pole "files" (base64 adres obrázků
  na hosted-images.matricula-online.eu), ty jdou stáhnout přímo.
"""
import base64, json, re, subprocess, sys, urllib.request, glob, shutil

UA = {"User-Agent": "Mozilla/5.0 (rodokmen)"}


def book(url):
    t = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8")
    files = json.loads("[" + re.search(r'"files": *\[(.*?)\]', t).group(1) + "]")
    labels = json.loads("[" + re.search(r'"labels": *\[(.*?)\]', t).group(1) + "]")
    return [base64.b64decode(f.split("/")[2] + "==").decode() for f in files], labels


def main():
    url = sys.argv[1].split("?")[0]
    files, labels = book(url)
    if sys.argv[2] == "info":
        print(len(files), "snímků;", labels[0], "…", labels[-1])
        return
    pg = int(sys.argv[2]); out = sys.argv[3]
    data = urllib.request.urlopen(urllib.request.Request(files[pg - 1], headers=UA), timeout=120).read()
    open(out, "wb").write(data)
    if len(sys.argv) > 4:
        m = shutil.which("magick") or sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))[0]
        subprocess.run([m, out, "-resize", "25%", out], check=True)
    print(out, labels[pg - 1], f"odkaz: {url}?pg={pg}")


if __name__ == "__main__":
    main()
