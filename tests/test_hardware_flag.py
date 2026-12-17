"""The ``--hardware`` / ``--camera`` switches: hardware tests must never run by accident."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO

HERE = Path(__file__).parent

SAMPLE = '''
import pytest

@pytest.mark.hardware
def test_talks_to_a_camera():
    pass

def test_needs_nothing():
    pass
'''


def run_pytest(cwd, *args, env=None):
    full_env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    full_env.update(env or {})
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rs", *args],
                          cwd=cwd, env=full_env, capture_output=True, text=True, timeout=120)


def summary(result):
    """{'passed': 2, 'skipped': 1, ...} from pytest's last line."""
    line = [l for l in result.stdout.splitlines() if re.search(r"\d+ (passed|skipped|failed|error)", l)][-1]
    return {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", line)}


@pytest.fixture
def sandbox(tmp_path):
    """A scratch project with this suite's conftest and a two-test file, so the flags are tested in isolation."""
    for name in ("conftest.py", "fakes.py"):
        shutil.copy(HERE / name, tmp_path / name)
    (tmp_path / "test_sample.py").write_text(SAMPLE)
    return tmp_path


def test_hardware_tests_are_skipped_by_default(sandbox):
    r = run_pytest(sandbox)
    assert summary(r) == {"passed": 1, "skipped": 1}
    assert "--hardware" in r.stdout                       # the skip reason says how to switch them on


def test_hardware_flag_runs_them(sandbox):
    assert summary(run_pytest(sandbox, "--hardware")) == {"passed": 2}


def test_naming_a_camera_implies_the_flag(sandbox):
    assert summary(run_pytest(sandbox, "--camera", "qhy")) == {"passed": 2}


def test_camera_names_are_validated(sandbox):
    r = run_pytest(sandbox, "--camera", "webcam")
    assert r.returncode != 0 and "invalid choice" in r.stderr


def test_the_marker_is_registered(sandbox):
    r = run_pytest(sandbox, "--markers")
    assert "@pytest.mark.hardware" in r.stdout


# ------------------------------------------------------------------- the real hardware module, in a subprocess
def real_hw(*args, **kw):
    return run_pytest(REPO, "tests/test_hardware.py", *args, **kw)


def test_real_hardware_tests_are_all_skipped_by_default():
    r = real_hw()
    counts = summary(r)
    assert set(counts) == {"skipped"} and counts["skipped"] >= 25
    assert r.returncode == 0


NO_PICAM = {"PICAM_LIBRARY": "/nonexistent/libpicam.so"}      # makes the ctypes Picam type unreachable anywhere


def test_unreachable_camera_is_skipped_with_a_reason_when_only_the_flag_is_given():
    r = real_hw("--hardware", "-k", "picam and identifies and not pylablib", env=NO_PICAM)
    assert summary(r)["skipped"] == 1
    assert "PICam library not found" in r.stdout and r.returncode == 0


def test_unreachable_camera_fails_when_it_was_asked_for_by_name():
    r = real_hw("--camera", "picam", "-k", "identifies", env=NO_PICAM)
    assert r.returncode != 0
    assert "requested with --camera" in r.stdout
    assert summary(r).get("error", 0) >= 1


def test_other_types_are_skipped_when_one_is_named():
    r = real_hw("--camera", "picam", "-k", "identifies and not picam", env=NO_PICAM)
    assert "only picam requested" in r.stdout
    assert summary(r)["skipped"] == 3 and r.returncode == 0           # fli, qhy, allied
