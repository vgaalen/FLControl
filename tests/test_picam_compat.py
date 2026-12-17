"""Unit tests for picam.compat's library search. Pure Python: no camera, no PICam SDK, no pylablib needed."""
import pytest

from picam import compat as pc
from picam.compat import PicamLibraryNotFound, find_picam_library


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


# ---- PICAM_LIBRARY override -------------------------------------------------------------------------

def test_env_var_pointing_to_file(tmp_path):
    lib = touch(tmp_path / "somewhere" / "libpicam.so.5.15.7")
    assert find_picam_library(env={pc.ENV_VAR: str(lib)}, platform="linux") == lib.resolve()


def test_env_var_pointing_to_folder(tmp_path):
    lib = touch(tmp_path / "rt" / "libpicam.so.5.15.7")
    assert find_picam_library(env={pc.ENV_VAR: str(lib.parent)}, platform="linux") == lib.resolve()


def test_env_var_invalid_raises_instead_of_falling_back(tmp_path):
    good = touch(tmp_path / "opt" / "libpicam.so.5.15.7")
    with pytest.raises(PicamLibraryNotFound, match=pc.ENV_VAR):
        find_picam_library(env={pc.ENV_VAR: str(tmp_path / "nope")}, platform="linux", linux_dirs=[good.parent])


def test_env_var_empty_folder_raises(tmp_path):
    with pytest.raises(PicamLibraryNotFound):
        find_picam_library(env={pc.ENV_VAR: str(tmp_path)}, platform="linux")


# ---- Linux search -----------------------------------------------------------------------------------

def test_linux_picks_highest_version_numerically(tmp_path):
    touch(tmp_path / "libpicam.so.5.9.2")
    newest = touch(tmp_path / "libpicam.so.5.15.7")   # a string sort would wrongly rank 5.9.2 higher
    touch(tmp_path / "libpicam.so.5.10.0")
    assert find_picam_library(env={}, platform="linux", linux_dirs=[tmp_path]) == newest.resolve()


def test_linux_symlinks_resolve_to_the_real_file(tmp_path):
    real = touch(tmp_path / "libpicam.so.5.15.7")
    try:
        (tmp_path / "libpicam.so").symlink_to(real.name)
        (tmp_path / "libpicam.so.5").symlink_to(real.name)
    except OSError:
        pytest.skip("cannot create symlinks here (Windows without privileges)")
    assert find_picam_library(env={}, platform="linux", linux_dirs=[tmp_path]) == real.resolve()


def test_linux_ignores_unrelated_files(tmp_path):
    touch(tmp_path / "libpicc.so.5.15.7")
    touch(tmp_path / "libpicam.txt")
    assert find_picam_library(env={}, platform="linux", linux_dirs=[tmp_path]) is None


def test_linux_first_matching_folder_wins(tmp_path):
    a = touch(tmp_path / "a" / "libpicam.so.5.1.0")
    touch(tmp_path / "b" / "libpicam.so.5.99.0")
    assert find_picam_library(env={}, platform="linux", linux_dirs=[a.parent, tmp_path / "b"]) == a.resolve()


def test_linux_missing_folders_are_fine(tmp_path):
    assert find_picam_library(env={}, platform="linux", linux_dirs=[tmp_path / "does" / "not" / "exist"]) is None


def test_linux_falls_back_to_ld_library_path(tmp_path):
    lib = touch(tmp_path / "custom" / "libpicam.so.5.15.7")
    env = {"LD_LIBRARY_PATH": f"/nonexistent{pc.os.pathsep}{lib.parent}"}
    assert find_picam_library(env=env, platform="linux", linux_dirs=[]) == lib.resolve()


# ---- Windows search (simulated with a fake Program Files) ------------------------------------------

@pytest.mark.parametrize("subdir", pc.WINDOWS_RUNTIME_SUBDIRS)
def test_windows_both_install_layouts(tmp_path, subdir):
    dll = touch(tmp_path / subdir / "Picam.dll")
    assert find_picam_library(env={"PROGRAMFILES": str(tmp_path)}, platform="win32") == dll.resolve()


def test_windows_nothing_installed(tmp_path):
    assert find_picam_library(env={"PROGRAMFILES": str(tmp_path)}, platform="win32") is None


# ---- configure_pylablib error path (does not need pylablib: fails before importing it) ---------------

def test_configure_with_missing_library_gives_actionable_message(tmp_path):
    with pytest.raises(PicamLibraryNotFound) as exc:
        pc.configure_pylablib(tmp_path / "libpicam.so.1")
    assert pc.ENV_VAR in str(exc.value) and "PICam SDK" in str(exc.value)


def test_configure_without_any_library_gives_actionable_message(monkeypatch):
    monkeypatch.setattr(pc, "find_picam_library", lambda: None)
    with pytest.raises(PicamLibraryNotFound, match="not found"):
        pc.configure_pylablib()
