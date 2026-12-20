"""Package reader for GEDCOM inputs: plain trees, folders and ZIPs. All data is invented."""
from __future__ import annotations

import hashlib
import io
import socket
import stat
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.gedcom_package import PUBLICATION_MAX_INPUT, open_package

TREE = (
    "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n2 FORM LINEAGE-LINKED\n1 CHAR UTF-8\n"
    "0 @I1@ INDI\n1 NAME Wren /Ashby/\n1 BIRT\n2 DATE 1801\n"
    "0 TRLR\n"
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _zip(path: Path, files, infos=()):
    with zipfile.ZipFile(str(path), "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        for info, data in infos:
            z.writestr(info, data)
    return path


def _codes(pkg):
    return [r.code for r in pkg.refusals]


def _tmp(tmp_path):
    d = tmp_path / "work"
    d.mkdir()
    return d


def test_plain_tree_is_a_package_without_a_root(tmp_path):
    ged = tmp_path / "family.ged"
    ged.write_text(TREE, encoding="utf-8")
    pkg = open_package(str(ged), str(_tmp(tmp_path)))
    assert pkg.refusals == ()
    assert pkg.input_kind == "gedcom"
    assert pkg.root is None
    assert pkg.gedcom == "family.ged" and Path(pkg.gedcom_path) == ged
    assert pkg.selection_digest == "sha256:" + hashlib.sha256(ged.read_bytes()).hexdigest()


def test_extension_is_only_a_hint(tmp_path):
    disguised = _zip(tmp_path / "tree.ged", {"family.ged": TREE})
    pkg = open_package(str(disguised), str(_tmp(tmp_path)))
    assert pkg.input_kind == "zip" and pkg.gedcom == "family.ged"
    text = tmp_path / "notes.txt"
    text.write_text(TREE, encoding="utf-8")
    assert open_package(str(text), str(tmp_path / "w2")).input_kind == "gedcom"


def test_not_a_tree(tmp_path):
    docs = _zip(tmp_path / "docs.zip", {"letter.docx": b"PK\x05\x06" + b"\0" * 18, "photo.jpg": b"\xff\xd8\xff\xd9"})
    pkg = open_package(str(docs), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["not_a_tree"]
    assert "family tree" in pkg.refusals[0].message
    junk = tmp_path / "x.bin"
    junk.write_bytes(b"\x00\x01")
    assert _codes(open_package(str(junk), str(tmp_path / "w2"))) == ["not_a_tree"]


def test_gedzip_is_an_unsupported_version(tmp_path):
    gdz = _zip(tmp_path / "tree.gdz", {"gedcom.ged": TREE.replace("5.5.1", "7.0")})
    pkg = open_package(str(gdz), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["version_unsupported"]
    assert "5.5.1" in pkg.refusals[0].correction


def test_zip_with_tree_and_media_extracts_inside_tmp(tmp_path):
    z = _zip(tmp_path / "in.zip", {"tree.ged": TREE, "media/a.jpg": b"\xff\xd8\xff\xd9", "media/": b""})
    work = _tmp(tmp_path)
    pkg = open_package(str(z), str(work))
    assert pkg.refusals == ()
    assert str(Path(pkg.root).resolve()).startswith(str(work.resolve()))
    assert (Path(pkg.root) / "media" / "a.jpg").read_bytes() == b"\xff\xd8\xff\xd9"
    assert {e.path for e in pkg.entries} == {"tree.ged", "media/a.jpg", "media/"}
    assert pkg.selection_digest == "sha256:" + hashlib.sha256(z.read_bytes()).hexdigest()


def test_two_trees_are_never_guessed(tmp_path):
    z = _zip(tmp_path / "two.zip", {"a.ged": TREE, "sub/b.ged": TREE})
    pkg = open_package(str(z), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["multiple_trees"]
    assert pkg.tree_candidates == ("a.ged", "sub/b.ged")
    chosen = open_package(str(z), str(tmp_path / "w2"), gedcom="sub/b.ged")
    assert chosen.refusals == () and chosen.gedcom == "sub/b.ged"


@pytest.mark.parametrize("name", ["../evil.ged", "/abs.jpg", "C:/x.jpg", "a\\b.jpg", "a//b.jpg", "./a.jpg"])
def test_unsafe_names_refuse_the_package(tmp_path, name):
    z = _zip(tmp_path / "bad.zip", {"tree.ged": TREE, name: b"x"})
    work = _tmp(tmp_path)
    pkg = open_package(str(z), str(work))
    assert _codes(pkg) == ["archive_entry_unsafe"]
    assert pkg.refusals[0].entry == name
    assert not any(work.rglob("*.ged"))


def test_case_and_unicode_collisions_refuse(tmp_path):
    z = _zip(tmp_path / "c.zip", {"tree.ged": TREE, "media/Ann.jpg": b"1", "media/ann.jpg": b"2"})
    assert _codes(open_package(str(z), str(_tmp(tmp_path)))) == ["archive_entry_unsafe"]
    z2 = _zip(tmp_path / "u.zip", {"tree.ged": TREE, "media/\u00e9.jpg": b"1", "media/e\u0301.jpg": b"2"})
    assert _codes(open_package(str(z2), str(tmp_path / "w2"))) == ["archive_entry_unsafe"]


def _set_encrypted(path: Path, name: str) -> None:
    """zipfile clears the encryption flag when it writes, so set bit 0 in both headers by hand."""
    data = bytearray(path.read_bytes())
    raw = name.encode()
    for sig, flag_at, name_at in ((b"PK\x03\x04", 6, 30), (b"PK\x01\x02", 8, 46)):
        pos = 0
        while (pos := data.find(sig, pos)) >= 0:
            if data[pos + name_at:pos + name_at + len(raw)] == raw:
                data[pos + flag_at] |= 0x1
            pos += 4
    path.write_bytes(bytes(data))


def _info(name, mode=None, flag=0):
    info = zipfile.ZipInfo(name)
    if mode is not None:
        info.external_attr = mode << 16
    info.flag_bits |= flag
    return info


@pytest.mark.parametrize("info", [
    _info("link.jpg", mode=stat.S_IFLNK | 0o777),
    _info("fifo", mode=stat.S_IFIFO | 0o644),
    _info("secret.jpg", flag=0x1),
])
def test_symlinks_special_files_and_encryption_refuse(tmp_path, info):
    z = _zip(tmp_path / "s.zip", {"tree.ged": TREE}, infos=[(info, b"target")])
    if info.filename == "secret.jpg":
        _set_encrypted(z, info.filename)
    pkg = open_package(str(z), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["archive_entry_unsafe"] and pkg.refusals[0].entry == info.filename


def test_nested_archive_refuses_by_content(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("x.txt", "x")
    z = _zip(tmp_path / "n.zip", {"tree.ged": TREE, "media/photo.jpg": inner.getvalue()})
    pkg = open_package(str(z), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["archive_entry_unsafe"] and pkg.refusals[0].entry == "media/photo.jpg"


def test_limits(tmp_path, monkeypatch):
    import engine.core.gedcom_package as gp

    many = {f"f{i}.txt": b"" for i in range(gp.MAX_ENTRIES)}
    many["tree.ged"] = TREE
    assert _codes(open_package(str(_zip(tmp_path / "m.zip", many)), str(tmp_path / "w1"))) == ["archive_limit"]

    bomb = _zip(tmp_path / "b.zip", {"tree.ged": TREE, "media/zero.jpg": b"\0" * 2_000_000})
    pkg = open_package(str(bomb), str(tmp_path / "w2"))
    assert _codes(pkg) == ["archive_limit"] and pkg.refusals[0].entry == "media/zero.jpg"

    monkeypatch.setattr(gp, "MAX_ENTRY_BYTES", 1000)
    big = _zip(tmp_path / "e.zip", {"tree.ged": TREE, "media/big.jpg": bytes(range(256)) * 8})
    assert _codes(open_package(str(big), str(tmp_path / "w3"))) == ["archive_limit"]

    monkeypatch.setattr(gp, "MAX_EXPANDED_BYTES", 100)
    assert _codes(open_package(str(_zip(tmp_path / "t.zip", {"tree.ged": TREE})), str(tmp_path / "w4"))) == ["archive_limit"]


def test_input_size_limit_applies_to_plain_trees_unless_lifted(tmp_path, monkeypatch):
    import engine.core.gedcom_package as gp

    monkeypatch.setattr(gp, "PUBLICATION_MAX_INPUT", 50)
    ged = tmp_path / "big.ged"
    ged.write_text(TREE, encoding="utf-8")
    assert _codes(open_package(str(ged), str(_tmp(tmp_path)))) == ["archive_limit"]
    assert open_package(str(ged), str(tmp_path / "w2"), max_input_bytes=None).refusals == ()
    assert PUBLICATION_MAX_INPUT == 50 * 1024 * 1024


def test_damaged_zip_refuses(tmp_path):
    noise = b"".join(hashlib.sha256(str(i).encode()).digest() for i in range(200))   # does not compress
    z = _zip(tmp_path / "d.zip", {"tree.ged": TREE, "media/a.jpg": b"\xff\xd8" + noise})
    data = bytearray(z.read_bytes())
    pos = data.find(b"media/a.jpg") + 40
    data[pos:pos + 20] = b"\x00" * 20
    z.write_bytes(bytes(data))
    pkg = open_package(str(z), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["archive_damaged"]


def test_folder_input_reads_in_place_and_refuses_symlinks(tmp_path):
    folder = tmp_path / "export"
    (folder / "media").mkdir(parents=True)
    (folder / "tree.ged").write_text(TREE, encoding="utf-8")
    (folder / "media" / "a.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    pkg = open_package(str(folder), str(_tmp(tmp_path)))
    assert pkg.refusals == () and pkg.input_kind == "folder" and Path(pkg.root) == folder
    assert pkg.selection_digest is None
    (folder / "media" / "link.jpg").symlink_to(folder / "media" / "a.jpg")
    assert _codes(open_package(str(folder), str(tmp_path / "w2"))) == ["archive_entry_unsafe"]


def test_tmp_dir_is_created_but_must_not_be_a_file(tmp_path):
    ged = tmp_path / "t.ged"
    ged.write_text(TREE, encoding="utf-8")
    assert open_package(str(ged), str(tmp_path / "new" / "dir")).refusals == ()
    with pytest.raises(ValueError):
        open_package(str(ged), str(ged))


# --- Review round 1 ----------------------------------------------------------------------------------------

def test_each_open_extracts_into_its_own_folder(tmp_path):
    z = _zip(tmp_path / "in.zip", {"tree.ged": TREE, "media/a.jpg": b"\xff\xd8\xff\xd9"})
    work = _tmp(tmp_path)
    first = open_package(str(z), str(work))
    second = open_package(str(z), str(work))
    assert first.ok and second.ok and first.root != second.root
    assert Path(first.gedcom_path).is_file() and Path(second.gedcom_path).is_file()


def test_only_stored_and_deflated_entries_are_read(tmp_path):
    z = tmp_path / "bz.zip"
    with zipfile.ZipFile(str(z), "w") as zz:
        zz.writestr("tree.ged", TREE)
        zz.writestr("media/a.jpg", b"\xff\xd8" + b"x" * 100, compress_type=zipfile.ZIP_BZIP2)
    pkg = open_package(str(z), str(_tmp(tmp_path)))
    assert _codes(pkg) == ["archive_entry_unsafe"] and pkg.refusals[0].entry == "media/a.jpg"


def test_a_file_and_a_folder_with_one_name_refuse_cleanly(tmp_path):
    z = _zip(tmp_path / "p.zip", {"tree.ged": TREE, "media": b"x", "media/a.jpg": b"\xff\xd8"})
    assert _codes(open_package(str(z), str(_tmp(tmp_path)))) == ["archive_entry_unsafe"]


def test_folder_directories_count_toward_the_entry_limit(tmp_path, monkeypatch):
    import engine.core.gedcom_package as gp

    folder = tmp_path / "export"
    folder.mkdir()
    (folder / "tree.ged").write_text(TREE, encoding="utf-8")
    for i in range(12):
        (folder / f"d{i}").mkdir()
    monkeypatch.setattr(gp, "MAX_ENTRIES", 10)
    assert _codes(open_package(str(folder), str(_tmp(tmp_path)))) == ["archive_limit"]
