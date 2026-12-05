#!/usr/bin/env python3
"""Crop a record from a downloaded page scan (from any portal).

Usage:
  crop.py <scan.jpg> <key> [x0,y0,x1,y1] [--contrast]
      x0..y1 = the record's area as fractions of the page width and height (0..1); without them the whole page is used.
      Saves sources/<key>.jpg (full resolution) and crops/<key>.jpg (scaled down to at most 1800 px for the web);
      an unmigrated workspace keeps zdroje/ and vyrezy/.
      --contrast = faded record: greyscale, whiten the paper and darken the writing (in both the full scan and the crop).

Crop generously: the whole record including the column headers, margin notes and signatures.
Needs ImageMagick (the `magick` command). The Czech alias --kontrast still works until every known workspace uses the English names.
"""
import glob, os, shutil, subprocess, sys
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows without -X utf8 too (cp1250 cannot encode e.g. "→")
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
# Faded scans: the lightest 35 % of pixels (paper) go to white, the darkest 2 % to black. This follows the brightness
# distribution, so it also works next to dark preprinted lines (a fixed -level would barely change the writing there).
CONTRAST_ARGS = ["-colorspace", "Gray", "-contrast-stretch", "2%x35%"]


def magick():
    """Path to ImageMagick; when it is missing, exit at once (before any download) with a clear message."""
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 has no magick; on Windows convert.exe is another program
    if not m:
        sys.exit("ImageMagick (the magick command) is missing. Install it (macOS: brew install imagemagick, "
                 "Windows: winget install ImageMagick.ImageMagick and restart Claude Code) and run the tool again.")
    return m


def _folder(root, new, old):
    """The workspace's folder: engine/core/layout.py decides (the Czech name while the workspace is unmigrated,
    tracked markers included); this copy of its rule is for running without the engine package on the path."""
    try:
        from engine.core.layout import FOLDERS, folder
        kind = next((k for k, names in FOLDERS.items() if names == (new, old)), None)
        if kind is not None:
            return folder(root, kind)
    except ImportError:
        pass
    import json as _json
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            project = _json.load(f)
        return os.path.join(root, new if isinstance(project, dict) and project.get("layout") == "english" else old)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):   # an unreadable or broken project.json: an existing workspace
        return os.path.join(root, old)
    markers = ("zdroje", "vyrezy", "dokumenty", os.path.join("data", "novinky.md"), os.path.join("data", "fary.json"), "pracovni")
    return os.path.join(root, old if any(os.path.exists(os.path.join(root, m)) for m in markers) else new)


def save_record_media(root, src, key, crop=None, contrast=False):
    """Save the full-resolution scan to sources/<key>.jpg and the web preview to crops/<key>.jpg (zdroje/ and vyrezy/ in an unmigrated workspace)."""
    if not os.path.isfile(src):
        raise ValueError(f"Source image not found: {src}")
    magick_bin = magick()
    root = os.path.abspath(root)
    full = os.path.join(_folder(root, "sources", "zdroje"), key + ".jpg")
    small = os.path.join(_folder(root, "crops", "vyrezy"), key + ".jpg")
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
                f"Area {crop} must be fractions 0..1 (x0 < x1, y0 < y1), not pixels, "
                "e.g. 0.1,0.25,0.9,0.6 = from 10 % to 90 % of the width and from 25 % to 60 % of the height."
            )
        w, h = (int(v) for v in subprocess.run(
            [magick_bin, src + "[0]", "-auto-orient", "-format", "%w %h", "info:"],
            capture_output=True, text=True, check=True,
        ).stdout.split())
        cmd += ["-crop", f"{round((x1 - x0) * w)}x{round((y1 - y0) * h)}+{round(x0 * w)}+{round(y0 * h)}", "+repage"]
    if contrast:
        cmd += CONTRAST_ARGS
    subprocess.run(cmd + ["+profile", "!icc,*", "+set", "comment", "-quality", "90", full], check=True)
    subprocess.run([magick_bin, full, "-resize", "1800x1800>", "-quality", "85", small], check=True)
    return {"record_id": key, "full": full, "preview": small, "contrast": bool(contrast), "crop": crop}


def main():
    use_contrast = "--kontrast" in sys.argv or "--contrast" in sys.argv
    args = [a for a in sys.argv[1:] if a not in ("--kontrast", "--contrast")]
    if len(args) < 2:
        sys.exit(__doc__)
    src, key = args[0], args[1]
    crop = args[2] if len(args) > 2 else None
    try:
        res = save_record_media(find_root(), src, key, crop=crop, contrast=use_contrast)
    except ValueError as exc:
        sys.exit(str(exc))
    print("saved:", res["full"], "and", res["preview"], "(contrast raised, note it in the transcription)" if use_contrast else "")


# --- Czech names kept until every known workspace uses the English names (issue #17) --
_DEPRECATED = {
    "KONTRAST": "CONTRAST_ARGS",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"crop.{name} is deprecated, use crop.{new}", DeprecationWarning, stacklevel=2)
    return globals()[new]


_module_getattr = __getattr__
_patched = {}   # English value saved when a test sets the old name, restored when it deletes it


class _CompatModule(type(sys.modules[__name__])):
    """Setting an old Czech name (e.g. monkeypatch.setattr in a test) sets the English one, which the code uses."""
    def __getattr__(self, name):   # a module subclass no longer falls back to the module-level __getattr__
        return _module_getattr(name)

    def __setattr__(self, name, value):
        new = _DEPRECATED.get(name)
        if new is not None:
            _warn_renamed(name, new)
            _patched.setdefault(new, vars(self)[new])
            name = new
        super().__setattr__(name, value)

    def __delattr__(self, name):
        new = _DEPRECATED.get(name)
        if new is not None and new in _patched:
            _warn_renamed(name, new)
            return super().__setattr__(new, _patched.pop(new))
        super().__delattr__(name)


def _warn_renamed(old, new):
    import warnings
    warnings.warn(f"crop.{old} is deprecated, use crop.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    main()
