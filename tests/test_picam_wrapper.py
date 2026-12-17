"""
Camera-free tests for the repo's own ctypes wrapper (``picam`` package), using the mock libpicam.

The wrapper locates the library through ``picam.compat.find_picam_library``, so the tests simply point
``PICAM_LIBRARY`` at the mock.
"""
import pytest

from conftest import ON_LINUX, REPO

pytestmark = pytest.mark.skipif(
    not (REPO / "picam" / "PiFunctions.py").exists(), reason="picam package not present on this branch")

needs_mock = pytest.mark.skipif(not ON_LINUX, reason="needs the Linux mock library")


@needs_mock
def test_error_code_descriptions(run_py, mock_lib):
    """Pure-Python lookup table; importing the module just needs *a* library to be loadable."""
    res = run_py("""
import picam.PiFunctions as pf
print(pf.ReturnPicamError(0), pf.ReturnPicamError(4))
""", env={"PICAM_LIBRARY": str(mock_lib)})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "PicamError_None PicamError_UnexpectedError"


@needs_mock
def test_wrapper_basic_calls_against_mock(run_py, mock_lib):
    res = run_py("""
import picam.PiFunctions as pf
print(pf.Picam_GetVersion())
pf.Picam_InitializeLibrary()
print(bool(pf.Picam_IsLibraryInitialized()))
cams, n = pf.Picam_GetAvailableCameraIDs()
print(n.value)
pf.Picam_UninitializeLibrary()
print(bool(pf.Picam_IsLibraryInitialized()))
""", env={"PICAM_LIBRARY": str(mock_lib)})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-4:] == ["(5, 99, 0, 0)", "True", "1", "False"]


@needs_mock
def test_wrapper_finds_library_in_folder(run_py, mock_lib):
    res = run_py("import picam.PiFunctions as pf; print(pf.Picam_GetVersion())",
                 env={"PICAM_LIBRARY": str(mock_lib.parent)})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "(5, 99, 0, 0)"


@needs_mock
def test_wrapper_reports_library_errors(run_py, mock_lib):
    res = run_py("""
import picam.PiFunctions as pf
print(pf.Picam_InitializeLibrary())
""", env={"PICAM_LIBRARY": str(mock_lib), "MOCK_PICAM_INIT_ERROR": "4"})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "PicamError_UnexpectedError"


def test_import_without_library_fails_clearly(run_py, tmp_path):
    res = run_py("import picam.PiFunctions", env={"PICAM_LIBRARY": str(tmp_path / "missing")})
    assert res.returncode != 0
    assert "PicamLibraryNotFound" in res.stderr and "NameError" not in res.stderr


def test_importing_the_package_does_not_need_the_sdk(run_py, tmp_path):
    """The pylablib camera lives in the same package, so `import picam` must work without the PICam library."""
    res = run_py("import picam; from picam import pylablib_cam, compat; print('ok')",
                 env={"PICAM_LIBRARY": str(tmp_path / "missing")})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "ok"


def test_picam_class_is_loaded_on_first_use_without_sdk(run_py, tmp_path):
    res = run_py("from picam import PiCam", env={"PICAM_LIBRARY": str(tmp_path / "missing")})
    assert res.returncode != 0 and "PicamLibraryNotFound" in res.stderr


@needs_mock
def test_picam_class_is_available_from_the_package(run_py, mock_lib):
    res = run_py("from picam import PiCam; import picam.ctypes_cam as m; print(PiCam is m.PiCam, PiCam.__name__)",
                 env={"PICAM_LIBRARY": str(mock_lib)})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "True PiCam"


def test_unknown_attribute_is_an_attribute_error(run_py):
    res = run_py("import picam; picam.Nope")
    assert "AttributeError" in res.stderr
