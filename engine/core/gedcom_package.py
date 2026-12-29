"""Open a GEDCOM input safely: a plain tree, a folder or a ZIP package.

`open_package` decides what the input is by its content, applies the size and archive rules, extracts a ZIP
into a folder the caller owns, and finds the one family tree. It never opens a network connection and never
writes outside `tmp_dir`. Problems with the input come back as `Refusal`s on the returned `Package`, so a
caller can show them; only a misuse by the caller (a `tmp_dir` that is a file) raises.

The caller owns `tmp_dir` and must keep it private to this process: the reader trusts that nobody else writes
into it while it works. Each call extracts into a new folder inside it, and the caller deletes `tmp_dir`.

See docs/superpowers/specs/2026-12-19-gedcom-source-media-fidelity-design.md, "Package checks".
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import threading
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

PUBLICATION_MAX_INPUT = 50 * 1024 * 1024   # a plain .ged or a ZIP as selected
MAX_ENTRIES = 2000
MAX_EXPANDED_BYTES = 500 * 1024 * 1024
MAX_ENTRY_BYTES = 25 * 1024 * 1024          # every entry except the tree itself
MAX_RATIO = 100

_ARCHIVE_SUFFIXES = (".zip", ".gdz", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz")
_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")
_CHUNK = 64 * 1024

MSG_NOT_A_TREE = "We need your family tree."
FIX_NOT_A_TREE = "Choose the .ged file exported by your genealogy program."
FIX_VERSION = "GEDCOM 7 and GEDZIP are not supported yet. Export GEDCOM 5.5.1 from your genealogy program."


@dataclass(frozen=True)
class Entry:
    path: str          # package-relative, "/" separators; directories end with "/"
    kind: str          # "file" or "dir"
    size: int          # bytes when expanded


@dataclass(frozen=True)
class Refusal:
    code: str
    message: str
    correction: str = ""
    entry: Optional[str] = None
    line: Optional[int] = None

    def as_dict(self) -> Dict[str, object]:
        out: Dict[str, object] = {"code": self.code, "message": self.message, "correction": self.correction}
        if self.entry is not None:
            out["entry"] = self.entry
        if self.line is not None:
            out["line"] = self.line
        return out


@dataclass(frozen=True)
class Package:
    input_path: str
    input_kind: str                      # "gedcom", "zip", "folder" or "unknown"
    input_bytes: int
    selection_digest: Optional[str]      # "sha256:<hex>" of the input bytes; None for a folder
    root: Optional[str]                  # folder package paths resolve against; None for a plain tree
    gedcom: Optional[str]                # package-relative name of the tree
    gedcom_path: Optional[str]           # absolute path of the tree
    entries: Tuple[Entry, ...] = ()
    refusals: Tuple[Refusal, ...] = ()
    tree_candidates: Tuple[str, ...] = ()
    max_input_bytes: Optional[int] = field(default=PUBLICATION_MAX_INPUT)

    @property
    def ok(self) -> bool:
        return not self.refusals


def looks_like_gedcom(head: bytes) -> bool:
    """True when the bytes start a GEDCOM: `0 HEAD` after an optional byte order mark."""
    for bom, enc in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if head.startswith(bom):
            text = head[len(bom):len(bom) + 40].decode(enc, "ignore")
            return text.lstrip().startswith("0 HEAD")
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    return head.lstrip()[:6] == b"0 HEAD"


def _is_zip(head: bytes) -> bool:
    return head[:4] in (b"PK\x03\x04", b"PK\x05\x06")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _unsafe_name(name: str) -> Optional[str]:
    """Why a package entry name is unsafe, or None."""
    if not name or "\x00" in name:
        return "empty or NUL in name"
    if "\\" in name:
        return "backslash in name"
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return "absolute name"
    parts = name.rstrip("/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "relative component in name"
    return None


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name.rstrip("/")).casefold()


def _refused(path: str, kind: str, size: int, digest: Optional[str], refusal: Refusal,
             entries: Tuple[Entry, ...] = (), max_input: Optional[int] = PUBLICATION_MAX_INPUT) -> Package:
    return Package(path, kind, size, digest, None, None, None, entries, (refusal,), (), max_input)


_DEFAULT = object()


def open_package(path: str, tmp_dir: str, gedcom: Optional[str] = None, *,
                 max_input_bytes: object = _DEFAULT) -> Package:
    """Identify, check and (for a ZIP) extract one input. `max_input_bytes` defaults to the publication
    limit; the local command passes None to lift it."""
    limit: Optional[int] = PUBLICATION_MAX_INPUT if max_input_bytes is _DEFAULT else max_input_bytes  # type: ignore[assignment]
    if os.path.exists(tmp_dir) and not os.path.isdir(tmp_dir):
        raise ValueError(f"tmp_dir is not a folder: {tmp_dir}")
    os.makedirs(tmp_dir, exist_ok=True)

    if os.path.isdir(path):
        return _open_folder(path, gedcom, limit)
    size = os.path.getsize(path)
    digest = _digest(path)
    if limit is not None and size > limit:
        return _refused(path, "unknown", size, digest, Refusal(
            "archive_limit", f"The selected file is larger than {limit // (1024 * 1024)} MB.",
            "Export the tree without photos, or choose fewer photos."), max_input=limit)
    with open(path, "rb") as f:
        head = f.read(512)
    if path.lower().endswith(".gdz"):
        return _refused(path, "zip" if _is_zip(head) else "unknown", size, digest,
                        Refusal("version_unsupported", "GEDZIP packages are not supported yet.", FIX_VERSION),
                        max_input=limit)
    if _is_zip(head):
        return _open_zip(path, tmp_dir, gedcom, size, digest, limit)
    if looks_like_gedcom(head):
        name = os.path.basename(path)
        return Package(path, "gedcom", size, digest, None, name, os.path.abspath(path),
                       (Entry(name, "file", size),), (), (name,), limit)
    return _refused(path, "unknown", size, digest, Refusal("not_a_tree", MSG_NOT_A_TREE, FIX_NOT_A_TREE),
                    max_input=limit)


def _pick_tree(trees: List[str], gedcom: Optional[str]) -> Tuple[Optional[str], Optional[Refusal]]:
    if gedcom is not None:
        if gedcom in trees:
            return gedcom, None
        return None, Refusal("not_a_tree", f"{gedcom} is not a family tree in this package.", FIX_NOT_A_TREE, gedcom)
    if not trees:
        return None, Refusal("not_a_tree", MSG_NOT_A_TREE, FIX_NOT_A_TREE)
    if len(trees) > 1:
        return None, Refusal("multiple_trees", "This package holds more than one family tree.",
                             "Choose one tree. The engine never guesses or combines trees.")
    return trees[0], None


def _open_zip(path: str, tmp_dir: str, gedcom: Optional[str], size: int, digest: str,
              limit: Optional[int]) -> Package:
    def refuse(code: str, message: str, entry: Optional[str] = None, correction: str = "") -> Package:
        return _refused(path, "zip", size, digest, Refusal(code, message, correction, entry), max_input=limit)

    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return refuse("archive_damaged", "The ZIP file is damaged.", None, "Create the ZIP again.")
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            return refuse("archive_limit", f"The ZIP holds more than {MAX_ENTRIES} entries.")
        seen: Dict[str, str] = {}
        total = 0
        file_names = {_fold(i.filename) for i in infos if not i.filename.endswith("/")}
        for info in infos:
            name = info.filename
            why = _unsafe_name(name)
            if why:
                return refuse("archive_entry_unsafe", f"Unsafe entry name ({why}).", name, "Create the ZIP again.")
            folded = _fold(name)
            if folded in seen:
                return refuse("archive_entry_unsafe", "Two entries have the same name.", name,
                              "Rename one of the files.")
            seen[folded] = name
            parts = folded.split("/")
            if any("/".join(parts[:i]) in file_names for i in range(1, len(parts))):
                return refuse("archive_entry_unsafe", "A file and a folder have the same name.", name)
            if info.flag_bits & 0x1:
                return refuse("archive_entry_unsafe", "The entry is encrypted.", name, "Create the ZIP without a password.")
            kind = stat.S_IFMT(info.external_attr >> 16)   # 0 when the archiver stored no type
            is_dir = name.endswith("/")
            if kind and kind != (stat.S_IFDIR if is_dir else stat.S_IFREG):
                return refuse("archive_entry_unsafe", "Only regular files and folders are allowed.", name)
            if is_dir:
                continue
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                # Other methods cannot be read with a bounded amount of memory.
                return refuse("archive_entry_unsafe", "The entry uses a compression method that is not supported.",
                              name, "Create the ZIP again with ordinary (deflate) compression.")
            if name.lower().endswith(_ARCHIVE_SUFFIXES):
                return refuse("archive_entry_unsafe", "Archives inside the package are not allowed.", name)
            total += info.file_size
            if total > MAX_EXPANDED_BYTES:
                return refuse("archive_limit", "The ZIP expands to more than "
                              f"{MAX_EXPANDED_BYTES // (1024 * 1024)} MB.")
            if info.file_size > MAX_ENTRY_BYTES and not name.lower().endswith(".ged"):
                return refuse("archive_limit", f"The file is larger than {MAX_ENTRY_BYTES // (1024 * 1024)} MB.", name)
            if info.file_size > MAX_RATIO * max(info.compress_size, 1):
                return refuse("archive_limit", "The file expands too much to be a photo or a tree.", name)

        root = tempfile.mkdtemp(prefix="package-", dir=tmp_dir)   # a new folder for every call
        entries: List[Entry] = []
        trees: List[str] = []
        nested: Optional[str] = None
        for info in infos:
            name = info.filename
            target = os.path.join(root, *name.rstrip("/").split("/"))
            if name.endswith("/"):
                os.makedirs(target, exist_ok=True)
                entries.append(Entry(name, "dir", 0))
                continue
            cap = info.file_size if name.lower().endswith(".ged") else min(info.file_size, MAX_ENTRY_BYTES)
            written = 0
            head = b""
            created = False
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                created = True
                with os.fdopen(fd, "wb") as out, zf.open(info) as src:
                    for chunk in iter(lambda: src.read(_CHUNK), b""):
                        written += len(chunk)
                        if written > cap:
                            raise OverflowError
                        if len(head) < 512:
                            head += chunk[:512 - len(head)]
                        out.write(chunk)
            except OverflowError:
                os.unlink(target)   # created by this call
                return refuse("archive_damaged", "The file does not match the size the ZIP declares.", name,
                              "Create the ZIP again.")
            except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError):
                if created:
                    os.unlink(target)
                return refuse("archive_damaged", "The ZIP file is damaged.", name, "Create the ZIP again.")
            if _is_zip(head):
                os.unlink(target)   # never read; refused below unless the package has no tree at all
                nested = nested or name
                continue
            entries.append(Entry(name, "file", written))
            if looks_like_gedcom(head):
                trees.append(name)

    trees.sort()
    chosen, refusal = _pick_tree(trees, gedcom)
    if nested and not (refusal and refusal.code == "not_a_tree"):
        refusal = Refusal("archive_entry_unsafe", "Archives inside the package are not allowed.",
                          "Unpack it, or leave it out.", nested)
    if refusal:
        return Package(path, "zip", size, digest, root, None, None, tuple(entries), (refusal,), tuple(trees), limit)
    return Package(path, "zip", size, digest, root, chosen, os.path.join(root, *chosen.split("/")),
                   tuple(entries), (), tuple(trees), limit)


def _open_folder(path: str, gedcom: Optional[str], limit: Optional[int]) -> Package:
    root = os.path.abspath(path)

    def refuse(code: str, message: str, entry: Optional[str] = None) -> Package:
        return _refused(root, "folder", 0, None, Refusal(code, message, "", entry), max_input=limit)

    entries: List[Entry] = []
    trees: List[str] = []
    seen: Dict[str, str] = {}
    total = 0
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        listing = []
        with os.scandir(os.path.join(root, *rel_dir.split("/")) if rel_dir else root) as it:
            for de in it:   # bounded before sorting, so a huge folder is never read in full
                listing.append(de)
                if len(entries) + len(listing) > MAX_ENTRIES:
                    return refuse("archive_limit", f"The folder holds more than {MAX_ENTRIES} entries.")
        for de in sorted(listing, key=lambda d: d.name):
            rel = f"{rel_dir}/{de.name}" if rel_dir else de.name
            if _fold(rel) in seen:
                return refuse("archive_entry_unsafe", "Two files have the same name.", rel)
            seen[_fold(rel)] = rel
            if de.is_symlink():
                return refuse("archive_entry_unsafe", "Links are not allowed.", rel)
            if de.is_dir(follow_symlinks=False):
                entries.append(Entry(rel + "/", "dir", 0))
                stack.append(rel)
                continue
            if not de.is_file(follow_symlinks=False):
                return refuse("archive_entry_unsafe", "Only regular files and folders are allowed.", rel)
            size = de.stat(follow_symlinks=False).st_size
            total += size
            if total > MAX_EXPANDED_BYTES:
                return refuse("archive_limit", "The folder is too large.")
            entries.append(Entry(rel, "file", size))
            with open(de.path, "rb") as f:
                if looks_like_gedcom(f.read(512)):
                    trees.append(rel)
    trees.sort()
    chosen, refusal = _pick_tree(trees, gedcom)
    if refusal:
        return Package(root, "folder", total, None, root, None, None, tuple(entries), (refusal,), tuple(trees), limit)
    return Package(root, "folder", total, None, root, chosen, os.path.join(root, *chosen.split("/")),
                   tuple(entries), (), tuple(trees), limit)


# --- Image checks -----------------------------------------------------------------------------------------

MAX_IMAGE_SIDE = 12_000
MAX_IMAGE_PIXELS = 50_000_000
_PILLOW_LOCK = threading.RLock()
_EXTENSIONS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
FIX_DECODER = "Install Pillow to include these photos, or retry with the tree alone."


def _sniff_image(head: bytes) -> Optional[str]:
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def _jpeg_size_file(path: str) -> Optional[Tuple[int, int]]:
    """Walk the JPEG's segments from the file, so metadata of any size before the frame header is skipped."""
    with open(path, "rb") as f:
        if f.read(2) != b"\xff\xd8":
            return None
        for _ in range(10_000):                     # far more segments than any real photo has
            pair = f.read(2)
            if len(pair) < 2 or pair[0] != 0xFF:
                return None
            marker = pair[1]
            while marker == 0xFF:                   # fill bytes
                nxt = f.read(1)
                if not nxt:
                    return None
                marker = nxt[0]
            if marker == 0x01 or 0xD0 <= marker <= 0xD7:
                continue
            raw = f.read(2)
            if len(raw) < 2:
                return None
            length = int.from_bytes(raw, "big")
            if length < 2:
                return None
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                frame = f.read(5)
                if len(frame) < 5:
                    return None
                return int.from_bytes(frame[3:5], "big"), int.from_bytes(frame[1:3], "big")
            f.seek(length - 2, os.SEEK_CUR)
    return None


def _png_size(data: bytes) -> Optional[Tuple[int, int]]:
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _webp_size(data: bytes) -> Optional[Tuple[int, int]]:
    kind = data[12:16]
    if kind == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        return (int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF)
    if kind == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X" and len(data) >= 30:
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return None


def _pillow_decoder():
    try:
        from PIL import Image, ImageFile  # optional: never a mandatory dependency of the engine
    except ImportError:
        return None

    def decode(path: str) -> Tuple[str, int, int]:
        import warnings
        # WeasyPrint allows truncated images. Serialize our changes to Pillow's process-wide settings.
        with _PILLOW_LOCK, warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            allow_truncated = ImageFile.LOAD_TRUNCATED_IMAGES
            pixel_limit = Image.MAX_IMAGE_PIXELS
            try:
                ImageFile.LOAD_TRUNCATED_IMAGES = False
                Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
                with Image.open(path) as im:
                    im.load()   # reads every pixel; a header alone proves nothing
                    return str(im.format or "").lower(), im.size[0], im.size[1]
            finally:
                ImageFile.LOAD_TRUNCATED_IMAGES = allow_truncated
                Image.MAX_IMAGE_PIXELS = pixel_limit
    return decode


def check_image(path: str, profile: str = "publication", decoder=None) -> Dict[str, object]:
    """Check one image offline. Publication needs a full decode; local reads the header and decodes when it can.

    `decoder(path) -> (format, width, height)` raises when the image does not decode. It defaults to Pillow when
    installed. Returns {"status", "format", "width", "height", "decoded"} and, unless ok, "message".
    """
    def result(status: str, fmt: Optional[str] = None, size: Optional[Tuple[int, int]] = None,
               decoded: bool = False, message: str = "") -> Dict[str, object]:
        out: Dict[str, object] = {"status": status, "format": fmt, "width": size[0] if size else None,
                                  "height": size[1] if size else None, "decoded": decoded}
        if message:
            out["message"] = message
        return out

    try:
        st = os.lstat(path)
    except OSError:
        return result("unsupported_format", message="The file is missing.")
    if not stat.S_ISREG(st.st_mode):
        return result("unsupported_format", message="Only regular files can be photos.")
    if st.st_size > MAX_ENTRY_BYTES:
        return result("unsupported_format", message=f"The photo is larger than {MAX_ENTRY_BYTES // (1024 * 1024)} MB.")
    with open(path, "rb") as f:
        head = f.read(64 * 1024)
    fmt = _sniff_image(head)
    expected = _EXTENSIONS.get(os.path.splitext(path)[1].lower())
    if fmt is None or expected is None:
        return result("unsupported_format", fmt, message="Only JPEG, PNG and WebP photos are supported.")
    if fmt != expected:
        return result("unsupported_format", fmt, message="The file's content does not match its name.")
    size = _jpeg_size_file(path) if fmt == "jpeg" else {"png": _png_size, "webp": _webp_size}[fmt](head)
    if not size or not all(size):
        return result("unsupported_format", fmt, message="The photo's header cannot be read.")
    if max(size) > MAX_IMAGE_SIDE or size[0] * size[1] > MAX_IMAGE_PIXELS:
        return result("unsupported_format", fmt, size, message="The photo has too many pixels.")

    decode = decoder or _pillow_decoder()
    if decode is None:
        if profile == "publication":
            return result("image_decoder_unavailable", fmt, size, message=FIX_DECODER)
        return result("ok", fmt, size)
    try:
        dfmt, width, height = decode(path)
    except Exception:  # noqa: BLE001 - any decoder failure means the photo will not print
        return result("unsupported_format", fmt, size, message="The photo is damaged and cannot be read.")
    if dfmt != fmt or (width, height) != size:
        return result("unsupported_format", fmt, size, message="The photo's content does not match its header.")
    return result("ok", fmt, size, decoded=True)


# --- Accounting entry points ------------------------------------------------------------------------------
# The report lives in gedcom_fidelity, which imports this module; these wrappers import it lazily so callers can
# reach open_package, account and resolve_path through one module.

def account(package: Package, profile: str = "publication", decoder=None) -> Dict[str, object]:
    """See gedcom_fidelity.account."""
    from .gedcom_fidelity import account as _account
    return _account(package, profile=profile, decoder=decoder)


def resolve_path(package: Package, value: Optional[str], base: str = "root") -> Dict[str, object]:
    """See gedcom_fidelity.resolve_path."""
    from .gedcom_fidelity import resolve_path as _resolve
    return _resolve(package, value, base=base)
