"""Shared fixtures for the camera-free PICam tests."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))                              # so `import picam.compat` works in-process
sys.path.insert(0, str(Path(__file__).parent / "mock_picam"))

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
