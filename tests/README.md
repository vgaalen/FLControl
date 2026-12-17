# Camera-free tests for the PICam interface

No camera and no Princeton Instruments SDK are needed.

    pip install pytest pylablib
    python -m pytest            # from the repository root

| File | What it covers | Needs |
|------|----------------|-------|
| `test_picam_compat.py` | Finding the PICam library (`PICAM_LIBRARY`, `/opt/PrincetonInstruments/...`, Windows folders, version ordering, symlinks) | nothing |
| `test_pylablib_mock.py` | pylablib's Picam backend running on Linux via `picam_compat`, against a mock `libpicam` | Linux, `pylablib`, a C compiler |
| `test_picam_wrapper.py` | The repo's own ctypes wrapper (`picam/`) against the same mock | Linux, `pylablib`, a C compiler |

Tests that need the mock library are skipped automatically when a compiler or pylablib is missing.

`mock_picam/` holds a tiny C stand-in for `libpicam.so`. It reports a configurable number of fake cameras
(`MOCK_PICAM_NUM_CAMERAS`) and can inject a library error (`MOCK_PICAM_INIT_ERROR=<code>`); every other function
just returns success. It checks loading, error handling and enumeration only, not real camera behaviour.

`test_import_without_library_fails_clearly` is an expected failure (xfail) documenting a known issue:
`import picam` raises a confusing `NameError` when the SDK is not installed.
