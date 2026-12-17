"""
Shared fixtures and command-line options for the CamControl tests.

* camera-free tests use the stand-ins from ``fakes.py`` (installed with the ``fake_modules`` family of fixtures)
* tests marked ``hardware`` talk to a real camera and only run with ``--hardware`` (see ``--camera``)
"""
import contextlib
import ctypes
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))                              # so `import picam.compat` works in-process
sys.path.insert(0, str(Path(__file__).parent / "mock_picam"))
sys.path.insert(0, str(Path(__file__).parent))

import fakes  # noqa: E402  (needs the path above)

ON_LINUX = sys.platform.startswith("linux")


@pytest.fixture(scope="session")
def mock_lib(tmp_path_factory):
    """Path of a freshly compiled mock libpicam (Linux only; needs pylablib and a C compiler)."""
    if not ON_LINUX:
        pytest.skip("mock PICam library is built for Linux only")
    pytest.importorskip("pylablib")
    import build_mock
    try:
        return build_mock.build(tmp_path_factory.mktemp("mock_picam"))
    except RuntimeError as err:  # no compiler: skip. A compile *error* (CalledProcessError) should fail loudly.
        pytest.skip(f"cannot build mock PICam library: {err}")


@pytest.fixture
def run_py():
    """Run a snippet in a fresh interpreter (pylablib loads its library once per process, so isolate)."""
    def _run(code, env=None, timeout=60):
        full_env = dict(os.environ)
        full_env.pop("PICAM_LIBRARY", None)
        for k in list(full_env):
            if k.startswith("MOCK_PICAM_"):
                del full_env[k]
        full_env["PYTHONPATH"] = str(REPO)
        full_env.update(env or {})
        return subprocess.run([sys.executable, "-c", code], cwd=REPO, env=full_env,
                              capture_output=True, text=True, timeout=timeout)
    return _run


# ------------------------------------------------------------------------------------------ hardware tests flag
CAMERA_KINDS = ("fli", "qhy", "allied", "picam", "picam-pylablib")


def pytest_addoption(parser):
    group = parser.getgroup("camcontrol", "CamControl hardware tests")
    group.addoption("--hardware", action="store_true", default=False,
                    help="also run the tests that talk to real cameras (marker: hardware)")
    group.addoption("--camera", action="append", default=[], choices=CAMERA_KINDS, metavar="KIND",
                    help="with --hardware: only test this camera type (repeatable; one of %s). "
                         "Naming a camera implies --hardware, and a named camera that cannot be reached "
                         "fails instead of being skipped." % ", ".join(CAMERA_KINDS))


def pytest_configure(config):
    config.addinivalue_line("markers", "hardware: talks to a real camera; only runs with --hardware")


def hardware_enabled(config):
    return bool(config.getoption("--hardware") or config.getoption("--camera"))


def pytest_collection_modifyitems(config, items):
    if hardware_enabled(config):
        return
    skip = pytest.mark.skip(reason="hardware test: add --hardware (and optionally --camera KIND) to run it")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


# --------------------------------------------------------------------------------------- fake vendor modules
@contextlib.contextmanager
def isolated_modules(prefixes=(), inject=None):
    """Temporarily swap modules in ``sys.modules``.

    Everything at or below ``prefixes`` (and the names in ``inject``) is removed, ``inject`` is installed, and on exit
    whatever the test imported meanwhile is dropped and the originals are restored. Camera modules therefore get
    re-imported against the fake SDKs, and later tests see the untouched world again.
    """
    inject = dict(inject or {})

    def hit(name):
        return name in inject or any(name == p or name.startswith(p + ".") for p in prefixes)

    saved = {n: m for n, m in sys.modules.items() if hit(n)}
    for n in saved:
        del sys.modules[n]
    sys.modules.update(inject)
    try:
        yield
    finally:
        for n in [n for n in sys.modules if hit(n)]:
            del sys.modules[n]
        sys.modules.update(saved)


@pytest.fixture
def fake_modules():
    """``fake_modules({"vmbpy": fake}, purge=("allied",))``: install fake modules, undone after the test."""
    stack = contextlib.ExitStack()

    def install(mapping, purge=()):
        stack.enter_context(isolated_modules(tuple(purge) + tuple(mapping), mapping))

    with stack:
        yield install


@pytest.fixture
def fli(fake_modules):
    """``fli("cred2")`` -> ``(first_light, fake_sdk)``: the real ``first_light`` package on a fake FLI SDK."""
    def install(model="cred2", **kwargs):
        sdk = fakes.make_fli_sdk(model, **kwargs)
        fake_modules({"first_light.FliSdk_V2": sdk}, purge=("first_light",))
        import first_light
        return first_light, sdk
    return install


@pytest.fixture
def qhy(fake_modules, monkeypatch):
    """``qhy()`` -> ``(QhyCam instance, fake_dll)``: the real ``qhy.QhyCam`` talking to a fake ``qhyccd.dll``."""
    def install(**kwargs):
        dll = fakes.FakeQhyDll(**kwargs)
        monkeypatch.setattr(ctypes.cdll, "LoadLibrary", lambda path: dll)
        try:
            import cv2  # noqa: F401  (qhy imports it; stub it where OpenCV is not installed)
            stubs = {}
        except ImportError:
            stubs = {"cv2": types.ModuleType("cv2")}
        fake_modules(stubs, purge=("qhy",))
        from qhy import QhyCam
        return QhyCam(), dll
    return install


@pytest.fixture
def allied(fake_modules):
    """``allied()`` -> ``(AlliedCam instance, fake_vmb_camera)``: ``allied.AlliedCam`` on a fake ``vmbpy``."""
    def install(**camera_kwargs):
        vmb = fakes.make_vmbpy([fakes.FakeVmbCamera(**camera_kwargs)])
        fake_modules({"vmbpy": vmb}, purge=("allied",))
        from allied import AlliedCam
        return AlliedCam(vmb.VmbSystem.get_instance(), vmb.cameras[0]), vmb.cameras[0]
    return install
