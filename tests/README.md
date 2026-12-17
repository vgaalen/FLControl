# Tests

    pip install pytest pytest-cov numpy pandas scipy astropy pillow matplotlib pylablib opencv-python-headless
    python -m pytest                       # everything that needs no camera
    python -m pytest --hardware            # ... plus the tests that talk to real cameras
    python -m pytest --camera qhy          # only that camera type (repeatable; implies --hardware)
    python -m pytest --cov --cov-report=term-missing     # coverage (settings in ../.coveragerc)

No camera, vendor SDK or Qt is needed for the default run. `vmbpy`, `PyQt6` and the First Light SDK are **not** required:
the tests replace them with the stand-ins in `fakes.py`. Tests needing the mock `libpicam` build it with the system C
compiler and are skipped if there is none.

## What is covered

| Area | File | Against |
|------|------|---------|
| First Light (C-Blue, C-Red One/Two/Three) | `test_fli.py` | `fakes.make_fli_sdk` |
| QHY (`qhy.QhyCam`) | `test_qhy.py` | `fakes.FakeQhyDll` (ctypes DLL) |
| Allied Vision (`allied.AlliedCam`) | `test_allied.py` | `fakes.make_vmbpy` |
| Picam, ctypes interface (`picam.ctypes_cam`) | `test_picam_ctypes_cam.py`, `test_picam_wrapper.py` | fake `Picam_*` functions / mock `libpicam` |
| Picam, pylablib interface | `test_picam_pylablib.py`, `test_pylablib_mock.py`, `test_picam_compat.py` | fake pylablib camera / mock `libpicam` |
| `cameras.py` (Demo, template, `Start`) | `test_cameras.py` | - |
| Old interface in `mappings.py` (Viewer.py) | `test_mappings_legacy.py` | fakes |
| `Capture.py`, `Execute.py` | `test_capture_execute.py` | a recording camera, FITS files in a temp folder |
| `fitting.py`, `shm.py` | `test_fitting.py`, `test_shm.py` | synthetic spots |
| Viewers (`AlignmentViewer.py`, `Viewer.py`) | `test_viewer_contract.py` | read statically: every `cam.<name>` they use must exist on each camera |
| Hardware switch | `test_hardware_flag.py` | pytest run in a subprocess |
| Hardware tests, checked without hardware | `test_hardware_selftest.py` | the same test bodies on fake cameras |

The GUIs themselves are not started (no display / Qt in a plain run), so their widget code shows as 0 % in the coverage
report; `test_viewer_contract.py` is what keeps them and the cameras in step. The vendor SDK wrappers
(`first_light/Fli*.py` etc.), vendor example scripts and scratch scripts are left out of the coverage report.

## Hardware tests (`test_hardware.py`)

Marked `hardware`; **skipped unless `--hardware` or `--camera` is given.**

* `--hardware`: every camera type is tried; one whose SDK or camera cannot be found is skipped, with the reason shown
  (`-rs`).
* `--camera KIND` (`fli`, `qhy`, `allied`, `picam`, `picam-pylablib`; repeatable): only those types, and one that
  cannot be reached **fails** instead of being skipped.

Each type gets the same checks: it identifies itself, its settings can be read, start/stop, a frame of the advertised
size arrives, several frames can be collected, and the exposure time can be changed and put back. Nothing else is
changed (no temperature set points, shutters or ROIs). For `picam` (ctypes) the PICam software demo camera does not
count as hardware. With several devices attached choose one with `CAMCONTROL_FLI_INDEX` / `CAMCONTROL_ALLIED_INDEX`.
The C-Blue is not shut down afterwards (its `shutdown()` waits for the sensor to warm up).

`QhyCam` loads `.\qhy\qhyccd.dll`; the test changes into the repository folder for that.

## Recording known defects

When a bug is found but not fixed yet, write the test for the correct behaviour and mark it
`@pytest.mark.xfail(strict=True, reason="...")`. It is reported as an expected failure; once the bug is fixed the test
passes, strict mode flags that, and the marker is removed. `pytest -rx` lists the open ones (currently none).

## Picam / PICam library tests

`mock_picam/` holds a tiny C stand-in for `libpicam.so`. It reports a configurable number of fake cameras
(`MOCK_PICAM_NUM_CAMERAS`) and can inject a library error (`MOCK_PICAM_INIT_ERROR=<code>`); every other function
just returns success. It checks loading, error handling and enumeration only, not real camera behaviour.
