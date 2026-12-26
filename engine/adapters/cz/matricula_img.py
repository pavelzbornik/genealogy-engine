# -*- coding: utf-8 -*-
"""Matricula without a browser: list the scans of a book and download a scan.

Matricula's terms prohibit automated retrieval. Explain this before asking the user. Run from the workspace root
with a live script allowance (`engine page layers matricula-online.eu --check script`).

python -I -X utf8 tools/matricula_img.py <book url> info
python -I -X utf8 tools/matricula_img.py <book url> <pg> <out.jpg> [preview]
python -I -X utf8 tools/matricula_img.py <public scan url> image <out.jpg>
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

UA = {"User-Agent": "genealogy-engine/0.1 (Matricula reader)"}


def check_url(url):
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.username is not None or parts.query or parts.fragment
            or parts.hostname not in ("data.matricula-online.eu", "hosted-images.matricula-online.eu",
                                      "img.data.matricula-online.eu")):
        sys.exit("Use a public HTTPS Matricula link without session parameters.")
    brake.check_banned(parts.hostname, url)


def book(url):
    t = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8")
    try:
        files = json.loads("[" + re.search(r'"files": *\[(.*?)\]', t).group(1) + "]")
        labels = json.loads("[" + re.search(r'"labels": *\[(.*?)\]', t).group(1) + "]")
    except (AttributeError, ValueError):
        sys.exit("No public scan list found in this book.")
    return [base64.b64decode(f.split("/")[2] + "==").decode() for f in files], labels


def main():
    if len(sys.argv) < 3 or (sys.argv[2] != "info" and len(sys.argv) < 4):
        sys.exit(__doc__)
    url, action = sys.argv[1:3]
    if action == "image":
        image, label = url, ""
    else:
        url = url.split("?")[0]
        check_url(url)
        files, labels = book(url)
        if not files or len(files) != len(labels):
            sys.exit("Missing scans or labels.")
        if action == "info":
            print(len(files), "scans;", labels[0], "...", labels[-1])
            return
        if not action.isdecimal() or not 1 <= int(action) <= len(files):
            sys.exit("Scan number outside this book.")
        index = int(action) - 1
        image, label = files[index], f"{labels[index]} link: {url}?pg={action}"
    if image.startswith("http://hosted-images.matricula-online.eu/"):
        image = "https://" + image[len("http://"):]
    check_url(image)
    out = sys.argv[3]
    data = urllib.request.urlopen(urllib.request.Request(image, headers=UA), timeout=120).read()
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        sys.exit("Matricula did not return a complete JPEG.")
    with open(out, "wb") as target:
        target.write(data)
    if len(sys.argv) > 4:
        m = shutil.which("magick") or sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))[0]
        subprocess.run([m, out, "-resize", "25%", out], check=True)
    print(out, label)


if __name__ == "__main__":
    main()
