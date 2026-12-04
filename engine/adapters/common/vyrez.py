#!/usr/bin/env python3
"""Výřez zápisu ze staženého snímku stránky (z jakéhokoli portálu).

Použití:
  vyrez.py <snimek.jpg> <klic> [x0,y0,x1,y1] [--kontrast]
      x0..y1 = oblast zápisu jako zlomky šířky a výšky stránky (0..1); bez nich se bere celá stránka.
      Uloží zdroje/<klic>.jpg (plné rozlišení) a vyrezy/<klic>.jpg (zmenšeno na max. 1800 px pro web).
      --kontrast = vybledlý zápis: šedá škála, papír vybělit a písmo ztmavit (obojí ve zdroje/ i vyrezy/).

Výřez dělejte velkoryse: celý zápis včetně hlavičky sloupců, okrajových poznámek a podpisů.
Potřebuje ImageMagick (příkaz `magick`).
"""
import glob, os, shutil, subprocess, sys
for _s in (sys.stdout, sys.stderr):   # UTF-8 výstup i na Windows bez -X utf8 (cp1250 neumí třeba „→“)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

def find_root(start=None):
    """Locate the genealogy workspace root (contains project.json or data/)."""
    env_root = os.environ.get("GENEALOGY_ROOT")
    if env_root:
        return os.path.abspath(env_root)
    cur = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isfile(os.path.join(cur, "project.json")) or os.path.isdir(os.path.join(cur, "data")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.abspath(start or os.getcwd())
        cur = parent


ROOT = find_root()
# Vybledlé snímky: nejsvětlejších 35 % pixelů (papír) do bílé, nejtmavší 2 % do černé. Řídí se rozložením jasu,
# takže funguje i vedle tmavých předtištěných linek (pevné -level by tam písmo skoro nezměnilo).
KONTRAST = ["-colorspace", "Gray", "-contrast-stretch", "2%x35%"]


def magick():
    """Cesta k ImageMagicku; když chybí, skončí hned (před stahováním) srozumitelnou hláškou."""
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 bez magick; na Windows je convert.exe jiný program
    if not m:
        sys.exit("Chybí ImageMagick (příkaz magick). Nainstaluj ho (macOS: brew install imagemagick, "
                 "Windows: winget install ImageMagick.ImageMagick a restart Claude Code) a spusť nástroj znovu.")
    return m


def save_record_media(root, src, key, crop=None, contrast=False):
    """Save full-resolution scan to zdroje/<key>.jpg and web preview to vyrezy/<key>.jpg."""
    if not os.path.isfile(src):
        raise ValueError(f"Source image not found: {src}")
    magick_bin = magick()
    root = os.path.abspath(root)
    full = os.path.join(root, "zdroje", key + ".jpg")
    small = os.path.join(root, "vyrezy", key + ".jpg")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    os.makedirs(os.path.dirname(small), exist_ok=True)
    cmd = [magick_bin, src, "-auto-orient"]
    if crop:
        parts = [float(v) for v in crop.split(",")] if isinstance(crop, str) else [float(v) for v in crop]
        if len(parts) != 4:
            raise ValueError(f"Crop {crop} must have 4 comma-separated fractions x0,y0,x1,y1 in 0..1.")
        x0, y0, x1, y1 = parts
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError(
                f"Oblast {crop} musí být zlomky 0..1 (x0 < x1, y0 < y1), ne pixely – "
                "např. 0.1,0.25,0.9,0.6 = od 10 % do 90 % šířky a od 25 % do 60 % výšky."
            )
        w, h = (int(v) for v in subprocess.run(
            [magick_bin, src + "[0]", "-auto-orient", "-format", "%w %h", "info:"],
            capture_output=True, text=True, check=True,
        ).stdout.split())
        cmd += ["-crop", f"{round((x1 - x0) * w)}x{round((y1 - y0) * h)}+{round(x0 * w)}+{round(y0 * h)}", "+repage"]
    if contrast:
        cmd += KONTRAST
    subprocess.run(cmd + ["+profile", "!icc,*", "+set", "comment", "-quality", "90", full], check=True)
    subprocess.run([magick_bin, full, "-resize", "1800x1800>", "-quality", "85", small], check=True)
    return {"record_id": key, "full": full, "preview": small, "contrast": bool(contrast), "crop": crop}


def main():
    kontrast = "--kontrast" in sys.argv or "--contrast" in sys.argv
    args = [a for a in sys.argv[1:] if a not in ("--kontrast", "--contrast")]
    if len(args) < 2:
        sys.exit(__doc__)
    src, key = args[0], args[1]
    crop = args[2] if len(args) > 2 else None
    try:
        res = save_record_media(find_root(), src, key, crop=crop, contrast=kontrast)
    except ValueError as exc:
        sys.exit(str(exc))
    print("uloženo:", res["full"], "a", res["preview"], "(zvýšený kontrast – poznamenej to v přepisu)" if kontrast else "")


if __name__ == "__main__":
    main()
