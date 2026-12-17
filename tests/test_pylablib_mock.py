"""
pylablib's Picam backend driven on Linux through picam.compat, against a mock libpicam (tests/mock_picam).

What this proves: the library is located and loaded, pylablib's calls reach it (calling convention, struct layout,
string and memory handling), library errors surface as PicamLibError, and the loader patch is well behaved.
What it cannot prove: behaviour of the real SDK or of a real camera.

Each scenario runs in a fresh interpreter because pylablib loads its library only once per process.
"""
import json
import sys

import pytest

from conftest import ON_LINUX

pytestmark = pytest.mark.skipif(not ON_LINUX, reason="Linux-only integration tests")

LIST_CAMERAS = """
import json
from picam.compat import import_picam
PI = import_picam()
print(json.dumps([list(c) for c in PI.list_cameras()]))
"""


def list_cameras(run_py, mock_lib, env_extra=None, lib_arg=None):
    env = {"PICAM_LIBRARY": str(lib_arg or mock_lib)}
    env.update(env_extra or {})
    res = run_py(LIST_CAMERAS, env=env)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_stock_pylablib_refuses_on_linux(run_py):
    """Canary: documents the problem we work around. If this starts failing, pylablib gained Linux support."""
    res = run_py("from pylablib.devices import PrincetonInstruments as PI; PI.list_cameras()")
    assert res.returncode != 0
    assert "only_windows_dlls" in res.stderr


def test_list_cameras_single(run_py, mock_lib):
    (cam,) = list_cameras(run_py, mock_lib)
    name, serial, model, interface = cam
    assert (name, serial) == ("Mock Sensor 0", "MOCK0001")
    assert model.startswith("Mock enum") and interface.startswith("Mock enum")


def test_list_cameras_none(run_py, mock_lib):
    assert list_cameras(run_py, mock_lib, {"MOCK_PICAM_NUM_CAMERAS": "0"}) == []


def test_list_cameras_several(run_py, mock_lib):
    cams = list_cameras(run_py, mock_lib, {"MOCK_PICAM_NUM_CAMERAS": "3"})
    assert [c[1] for c in cams] == ["MOCK0001", "MOCK0002", "MOCK0003"]


def test_library_found_via_folder_in_env_var(run_py, mock_lib):
    assert len(list_cameras(run_py, mock_lib, lib_arg=mock_lib.parent)) == 1


def test_library_error_becomes_picam_lib_error(run_py, mock_lib):
    res = run_py(LIST_CAMERAS, env={"PICAM_LIBRARY": str(mock_lib), "MOCK_PICAM_INIT_ERROR": "4"})
    assert res.returncode != 0
    assert "PicamLibError" in res.stderr
    assert "Picam_InitializeLibrary" in res.stderr and "PicamError_UnexpectedError" in res.stderr


def test_other_libraries_still_load_with_patched_loader(run_py, mock_lib):
    """The loader wrapper must only redirect picam.dll and leave every other device library alone."""
    res = run_py(f"""
from picam import compat as picam_compat
picam_compat.configure_pylablib({str(mock_lib)!r})
from pylablib.devices.utils import load_lib
libc = load_lib.load_lib("libc.so.6", locations=("global",))
print(libc.strlen(b"abcd"))
""")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "4"


def test_reset_restores_pylablib_loader(run_py, mock_lib):
    res = run_py(f"""
from picam import compat as picam_compat
from pylablib.devices.utils import load_lib
original = load_lib.load_lib
picam_compat.configure_pylablib({str(mock_lib)!r})
patched = load_lib.load_lib
picam_compat.configure_pylablib({str(mock_lib)!r})       # idempotent: must not stack a second wrapper
assert load_lib.load_lib is patched and patched is not original
picam_compat.reset_pylablib_configuration()
assert load_lib.load_lib is original
print("ok")
""")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "ok"


def test_missing_library_error_is_clear(run_py):
    res = run_py("from picam.compat import import_picam; import_picam()",
                 env={"PICAM_LIBRARY": "/nonexistent/libpicam.so"})
    assert res.returncode != 0
    assert "PicamLibraryNotFound" in res.stderr and "PICAM_LIBRARY" in res.stderr
