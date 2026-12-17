"""
Camera-free tests for the repo's own ctypes wrapper (``picam`` package) on Linux, using the mock libpicam.

The wrapper hardcodes the library path in ``picam/PiFunctions.py``; to run against the mock without editing the
wrapper, the snippet below makes ``ctypes.cdll.LoadLibrary`` return the mock for that path.
"""
import pytest

from conftest import ON_LINUX, REPO

pytestmark = pytest.mark.skipif(
    not (REPO / "picam" / "PiFunctions.py").exists(), reason="picam package not present on this branch")

PATCH_LOADER = """
import ctypes
_real = ctypes.cdll.LoadLibrary
ctypes.cdll.LoadLibrary = lambda path: _real({mock!r})
"""


@pytest.mark.skipif(not ON_LINUX, reason="needs the Linux mock library")
def test_error_code_descriptions(run_py, mock_lib):
    """Pure-Python lookup table; importing the module just needs *a* library to be loadable."""
    res = run_py(PATCH_LOADER.format(mock=str(mock_lib)) + """
import picam.PiFunctions as pf
print(pf.ReturnPicamError(0), pf.ReturnPicamError(4))
""")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "PicamError_None PicamError_UnexpectedError"


@pytest.mark.skipif(not ON_LINUX, reason="needs the Linux mock library")
def test_wrapper_basic_calls_against_mock(run_py, mock_lib):
    res = run_py(PATCH_LOADER.format(mock=str(mock_lib)) + """
import picam.PiFunctions as pf
print(pf.Picam_GetVersion())
pf.Picam_InitializeLibrary()
print(bool(pf.Picam_IsLibraryInitialized()))
cams, n = pf.Picam_GetAvailableCameraIDs()
print(n.value)
pf.Picam_UninitializeLibrary()
print(bool(pf.Picam_IsLibraryInitialized()))
""")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-4:] == ["(5, 99, 0, 0)", "True", "1", "False"]


@pytest.mark.skipif(not ON_LINUX, reason="needs the Linux mock library")
def test_wrapper_reports_library_errors(run_py, mock_lib):
    res = run_py(PATCH_LOADER.format(mock=str(mock_lib)) + """
import picam.PiFunctions as pf
print(pf.Picam_InitializeLibrary())
""", env={"MOCK_PICAM_INIT_ERROR": "4"})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "PicamError_UnexpectedError"


@pytest.mark.xfail(reason="Known issue: without the SDK, `import picam` dies with a NameError (PiFunctions.py swallows the "
                          "load failure, then dereferences the missing library). Should raise a clear ImportError/OSError. "
                          "Also hardcodes version 5.15.7. See picam_compat.find_picam_library.", strict=False)
def test_import_without_library_fails_clearly(run_py):
    res = run_py("""
import ctypes
def _fail(path): raise OSError("library missing")
ctypes.cdll.LoadLibrary = _fail
import picam.PiFunctions
""")
    assert "NameError" not in res.stderr
