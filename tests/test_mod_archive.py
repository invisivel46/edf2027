import json
from pathlib import Path
import stat
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mod_archive import export_mod_archive, install_mod_archive


MANIFEST = json.dumps({"format": "edf2027-mod-v1", "id": "city-waves",
                       "name": "City Waves", "version": "1.0", "requires": []})


def _archive(path, entries):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, content in entries:
            bundle.writestr(name, content)


@pytest.mark.parametrize("wrapped", [False, True])
def test_imports_pack_and_prevents_duplicate_install(tmp_path, wrapped):
    archive = tmp_path / "city.zip"
    prefix = "shared-pack/" if wrapped else ""
    _archive(archive, [(prefix, b"")] if wrapped else [])
    with zipfile.ZipFile(archive, "a") as bundle:
        bundle.writestr(prefix + "mod.json", MANIFEST)
        bundle.writestr(prefix + "scripts/mission.cfg", "requiremission M202\nspawn ant 2 10\n")
        bundle.writestr(prefix + "assets/Map01/Map01.xMap", b"modified map")
    mods = tmp_path / "mods"
    installed = install_mod_archive(archive, mods)
    assert installed.id == "city-waves"
    assert installed.root == (mods / "city-waves").resolve()
    assert (installed.root / "scripts" / "mission.cfg").read_text() == (
        "requiremission M202\nspawn ant 2 10\n")
    assert (installed.root / "assets" / "Map01" / "Map01.xMap").read_bytes() == b"modified map"
    with pytest.raises(ValueError, match="already installed"):
        install_mod_archive(archive, mods)


@pytest.mark.parametrize("extra,match", [
    ("shared-pack/../escape.txt", "unsafe ZIP path"),
    ("outside.txt", "outside its mod folder"),
    ("shared-pack/assets/Map01/CON.dds", "Windows reserved ZIP path"),
])
def test_rejects_unsafe_paths_without_installing(tmp_path, extra, match):
    archive = tmp_path / "unsafe.zip"
    _archive(archive, [("shared-pack/mod.json", MANIFEST), (extra, b"bad")])
    with pytest.raises(ValueError, match=match):
        install_mod_archive(archive, tmp_path / "mods")
    assert not (tmp_path / "mods" / "city-waves").exists()


def test_rejects_duplicate_paths_ignoring_case_and_symlinks(tmp_path):
    duplicate = tmp_path / "duplicate.zip"
    _archive(duplicate, [("mod.json", MANIFEST), ("assets/Wall.dds", b"a"),
                         ("assets/wall.DDS", b"b")])
    with pytest.raises(ValueError, match="duplicate ZIP path"):
        install_mod_archive(duplicate, tmp_path / "mods")
    symlink = tmp_path / "symlink.zip"
    with zipfile.ZipFile(symlink, "w") as bundle:
        bundle.writestr("mod.json", MANIFEST)
        link = zipfile.ZipInfo("assets/external")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(link, "../../other")
    with pytest.raises(ValueError, match="symlink"):
        install_mod_archive(symlink, tmp_path / "mods")


def test_invalid_pack_cleans_temporary_extraction(tmp_path):
    archive = tmp_path / "invalid.zip"
    _archive(archive, [("mod.json", json.dumps({
        "format": "edf2027-mod-v1", "id": "city-waves", "name": "City Waves",
        "version": "1.0", "requires": "invalid",
    })), ("assets/Map01/Map01.xMap", b"partial data")])
    mods = tmp_path / "mods"
    with pytest.raises(ValueError, match="requires must be a list"):
        install_mod_archive(archive, mods)
    assert list(mods.iterdir()) == []


def test_export_roundtrip_and_no_partial_replacement(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "mod.json").write_text(MANIFEST, encoding="utf-8")
    (source / "scripts").mkdir()
    (source / "scripts" / "mission.cfg").write_text("spawn ant 2 10\n", encoding="utf-8")
    from mod_manager import read_mod
    mod = read_mod(source)
    archive = tmp_path / "shared.zip"
    assert export_mod_archive(mod, archive) == archive
    imported = install_mod_archive(archive, tmp_path / "mods")
    assert (imported.root / "scripts" / "mission.cfg").read_text() == "spawn ant 2 10\n"
    before = archive.read_bytes()
    with pytest.raises(ValueError, match="outside"):
        export_mod_archive(mod, source / "own.zip")
    assert archive.read_bytes() == before
    (source / "scripts" / "mission.cfg").unlink()
    (source / "scripts" / "mission.cfg").symlink_to(tmp_path / "missing.cfg")
    with pytest.raises(ValueError, match="symlink"):
        export_mod_archive(mod, archive)
    assert archive.read_bytes() == before
