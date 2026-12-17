"""
Locate the Princeton Instruments PICam runtime and make pylablib use it on Windows *and* Linux.

Why this is needed
------------------
pylablib's Picam backend only works on Windows out of the box:

1. ``pylablib.devices.utils.load_lib.load_lib`` raises ``OSError`` on non-Windows platforms unless
   ``pll.par["devices/only_windows_dlls"]`` is set to ``False``.
2. ``pylablib.devices.PrincetonInstruments.picam_lib`` hardcodes the library name ``picam.dll`` and
   searches the Windows "Program Files" folder, so it can never find ``libpicam.so.<version>``.

``configure_pylablib()`` fixes both without modifying pylablib: it clears the platform guard and wraps
pylablib's loader so that the request for ``picam.dll`` is redirected to the real PICam library.

Usage
-----
    from picam_compat import import_picam
    PrincetonInstruments = import_picam()       # configures pylablib, then imports the device package
    print(PrincetonInstruments.list_cameras())

The library location is found automatically; set the ``PICAM_LIBRARY`` environment variable (to the
library file or to the folder that contains it) to override.
"""

import os
import re
import sys
from pathlib import Path

ENV_VAR = "PICAM_LIBRARY"

# Default install location of the PICam Linux SDK runtime (``picam_sdk.run``)
LINUX_RUNTIME_DIRS = ("/opt/PrincetonInstruments/picam/runtime",)
# Both layouts occur on Windows: the PICam runtime installer and the LightField-style layout
WINDOWS_RUNTIME_SUBDIRS = (
    "Common Files/Princeton Instruments/Picam/Runtime",
    "Princeton Instruments/PICam/Runtime",
)
WINDOWS_LIB_NAMES = ("Picam.dll", "picam.dll")
LINUX_LIB_GLOB = "libpicam.so*"

# pylablib asks for one of these names (see picam_lib.PicamLib.initlib)
_PYLABLIB_LIB_NAMES = ("picam.dll", "picam32.dll")


class PicamLibraryNotFound(FileNotFoundError):
    """The PICam runtime library could not be located."""


def _version_key(path):
    """Sort key for e.g. ``libpicam.so.5.15.7``: compare the numeric suffix, so 5.15.7 > 5.9.2."""
    nums = re.findall(r"\d+", path.name.split(".so", 1)[-1])
    return tuple(int(n) for n in nums)


def _pick_best(files):
    """Highest-version library among `files` (symlinks to the same file counted once)."""
    unique = {}
    for f in files:
        if f.is_file():
            unique.setdefault(f.resolve(), f)
    if not unique:
        return None
    # Prefer the highest version; for equal versions prefer the unversioned/shortest name
    best = max(unique.values(), key=lambda p: (_version_key(p), -len(p.name)))
    return best.resolve()


def _find_in_dir(folder, platform):
    folder = Path(folder)
    if not folder.is_dir():
        return None
    if platform.startswith("win"):
        return _pick_best([folder / n for n in WINDOWS_LIB_NAMES])
    return _pick_best(folder.glob(LINUX_LIB_GLOB))


def find_picam_library(env=None, platform=None, linux_dirs=None):
    """
    Find the PICam runtime library.

    Search order: ``PICAM_LIBRARY`` environment variable, the standard install folders for the platform,
    and finally the folders on ``LD_LIBRARY_PATH`` on Linux. Returns a ``Path`` or ``None``.
    If ``PICAM_LIBRARY`` is set but invalid, :class:`PicamLibraryNotFound` is raised rather than silently
    falling back to another installation.

    `env`, `platform` and `linux_dirs` default to ``os.environ``, ``sys.platform`` and
    :data:`LINUX_RUNTIME_DIRS`; they exist so the search can be tested without touching the real system.
    """
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    linux_dirs = LINUX_RUNTIME_DIRS if linux_dirs is None else linux_dirs

    override = env.get(ENV_VAR)
    if override:
        p = Path(override).expanduser()
        found = p.resolve() if p.is_file() else _find_in_dir(p, platform)
        if found is None:
            raise PicamLibraryNotFound(f"{ENV_VAR}={override!r} is neither a library file nor a folder containing one")
        return found

    if platform.startswith("win"):
        roots = [env.get(v) for v in ("PROGRAMFILES", "PROGRAMW6432", "PROGRAMFILES(X86)")]
        for root in filter(None, roots):
            for sub in WINDOWS_RUNTIME_SUBDIRS:
                found = _find_in_dir(Path(root) / sub, platform)
                if found:
                    return found
        return None

    for d in linux_dirs:
        found = _find_in_dir(d, platform)
        if found:
            return found
    for d in filter(None, env.get("LD_LIBRARY_PATH", "").split(os.pathsep)):
        found = _find_in_dir(d, platform)
        if found:
            return found
    return None


# --- pylablib configuration -------------------------------------------------------------------------

_target = None            # library path the patched loader redirects to
_original_load_lib = None  # pylablib's own load_lib, saved while patched


def _patched_load_lib(name, *args, **kwargs):
    names = [name] if isinstance(name, str) else list(name)
    if _target is not None and any(n.lower() in _PYLABLIB_LIB_NAMES for n in names):
        # Same call pylablib would make, but with the real file name in the real folder
        kwargs["locations"] = (str(_target.parent),)
        return _original_load_lib(_target.name, *args, **kwargs)
    return _original_load_lib(name, *args, **kwargs)


def configure_pylablib(lib_path=None):
    """
    Make pylablib's Princeton Instruments backend load the PICam runtime on this platform.

    Must be called before the first camera call (pylablib loads the library lazily).
    Returns the library path in use. Safe to call repeatedly.
    """
    global _target, _original_load_lib
    path = Path(lib_path).resolve() if lib_path else find_picam_library()
    if path is None or not path.is_file():
        raise PicamLibraryNotFound(
            "PICam runtime library not found. Install the PICam SDK from Princeton Instruments "
            f"or set {ENV_VAR} to the library file (Linux: libpicam.so.*, Windows: Picam.dll)."
        )

    import pylablib as pll
    from pylablib.devices.utils import load_lib

    if sys.platform.startswith("win"):
        pll.par["devices/dlls/picam"] = str(path.parent)
        if hasattr(os, "add_dll_directory"):  # lets Picam.dll find the other DLLs next to it
            os.add_dll_directory(str(path.parent))
    else:
        pll.par["devices/only_windows_dlls"] = False
        _target = path
        if load_lib.load_lib is not _patched_load_lib:
            _original_load_lib = load_lib.load_lib
            load_lib.load_lib = _patched_load_lib
    return path


def reset_pylablib_configuration():
    """Undo the loader patch (mainly for tests). Does not unload an already loaded library."""
    global _target, _original_load_lib
    if _original_load_lib is not None:
        from pylablib.devices.utils import load_lib
        load_lib.load_lib = _original_load_lib
    _target = None
    _original_load_lib = None


def import_picam(lib_path=None):
    """Configure pylablib for this platform and return the ``pylablib.devices.PrincetonInstruments`` package."""
    configure_pylablib(lib_path)
    from pylablib.devices import PrincetonInstruments
    return PrincetonInstruments
