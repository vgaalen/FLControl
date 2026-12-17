"""
Communication tests with real cameras.

They are skipped unless you ask for them:

    python -m pytest --hardware                      # every camera type that can be reached
    python -m pytest --camera qhy                    # one type (repeatable; implies --hardware)
    python -m pytest --camera allied --camera fli

Without ``--camera`` a type whose SDK or camera is not there is skipped with the reason. With ``--camera`` it
fails instead, so a missing device is never mistaken for a pass.

The tests only read from the camera, except ``test_exposure_time_can_be_changed_and_restored``, which changes the
exposure time and puts the original value back. They never change temperature set points, shutters or ROIs.

Environment variables for setups with several devices: ``CAMCONTROL_FLI_INDEX`` and ``CAMCONTROL_ALLIED_INDEX`` pick
the camera from the list (default 0).
"""
import contextlib
import os
import time
from unittest import mock

import numpy as np
import pytest

from conftest import CAMERA_KINDS, REPO

pytestmark = pytest.mark.hardware

SLOW_SHUTDOWN = {"Cblue"}      # its shutdown() warms the sensor to 15 C first, which can take minutes


class Unavailable(Exception):
    """The SDK, driver or camera for this camera type is not there."""


# ----------------------------------------------------------------------------------------------- connecting
def connect_fli(stack):
    try:
        import first_light
    except Exception as err:      # missing FLISDK_DIR, missing libFliSdk, ...
        raise Unavailable(f"First Light SDK cannot be loaded ({err!r})")
    try:
        with mock.patch("builtins.input", return_value=os.environ.get("CAMCONTROL_FLI_INDEX", "0")):
            return first_light.start_fli_cam()
    except (ConnectionError, IndexError) as err:
        raise Unavailable(f"no First Light camera found ({err!r})")


def connect_qhy(stack):
    try:
        from qhy import QhyCam
    except Exception as err:
        raise Unavailable(f"qhy module cannot be imported ({err!r})")
    stack.callback(os.chdir, os.getcwd())
    os.chdir(REPO)                # the DLL is loaded as .\qhy\qhyccd.dll
    try:
        return QhyCam()
    except OSError as err:
        raise Unavailable(f"qhyccd.dll cannot be loaded ({err!r})")
    except AttributeError as err:
        if "camhandle" in str(err):
            raise Unavailable("no QHY camera found")
        raise


def connect_allied(stack):
    try:
        import vmbpy
    except ImportError as err:
        raise Unavailable(f"vmbpy is not installed ({err!r})")
    import cameras
    try:
        system = vmbpy.VmbSystem.get_instance()
        stack.enter_context(system)
        found = system.get_all_cameras()
    except Exception as err:
        raise Unavailable(f"Vimba system cannot be opened ({err!r})")
    if not found:
        raise Unavailable("no Allied Vision camera found")
    cam = found[int(os.environ.get("CAMCONTROL_ALLIED_INDEX", "0"))]
    stack.enter_context(cam)
    return cameras.Start("Allied", interface=system, cam=cam)


def connect_picam(stack):
    from picam.compat import PicamLibraryNotFound, find_picam_library
    try:
        if find_picam_library() is None:
            raise PicamLibraryNotFound("not in the standard locations and PICAM_LIBRARY is not set")
    except PicamLibraryNotFound as err:
        raise Unavailable(f"PICam library not found ({err})")
    import cameras
    cam = cameras.Start("PI")
    serial = cam.camid.serial_number
    serial = serial.decode(errors="ignore") if isinstance(serial, bytes) else str(serial)
    if serial.startswith("Demo"):
        # the ctypes wrapper falls back to PICam's software demo camera when nothing is attached
        cam.shutdown()
        raise Unavailable("only the PICam demo camera is available (no Princeton Instruments camera attached)")
    return cam


def connect_picam_pylablib(stack):
    from picam.compat import PicamLibraryNotFound
    import cameras
    try:
        return cameras.Start("PI-pylablib")
    except (PicamLibraryNotFound, ImportError, ConnectionError) as err:
        raise Unavailable(f"pylablib Picam not usable ({err})")


CONNECT = {"fli": connect_fli, "qhy": connect_qhy, "allied": connect_allied, "picam": connect_picam,
           "picam-pylablib": connect_picam_pylablib}
assert set(CONNECT) == set(CAMERA_KINDS)


@pytest.fixture(scope="module", params=CAMERA_KINDS)
def hw(request):
    """The connected camera of one type, shared by all tests of this module and shut down afterwards."""
    kind = request.param
    chosen = request.config.getoption("--camera")
    if chosen and kind not in chosen:
        pytest.skip(f"only {', '.join(chosen)} requested")
    stack = contextlib.ExitStack()
    try:
        cam = CONNECT[kind](stack)
    except Unavailable as err:
        stack.close()
        if chosen:
            pytest.fail(f"{kind} was requested with --camera but cannot be reached: {err}", pytrace=False)
        pytest.skip(f"{kind}: {err}")
    except BaseException:
        stack.close()
        raise
    try:
        yield cam
    finally:
        try:
            cam.Stop()
            if type(cam).__name__ not in SLOW_SHUTDOWN:
                cam.shutdown()
        finally:
            stack.close()


def number(reading):
    """Float inside a camera reading: plain numbers, ``(ok, value)`` tuples, ``"12.5, 1"`` strings."""
    if isinstance(reading, (tuple, list)):
        reading = reading[-1]
    if isinstance(reading, str):
        reading = reading.replace("dB", "").split(",")[0]
    try:
        return float(reading)
    except (TypeError, ValueError):
        return None


def grab(cam, timeout=15.0):
    """Latest frame; cameras that fill a background buffer return zeros until the first frame arrives."""
    deadline = time.time() + timeout
    while True:
        img = np.asarray(cam.getImage())
        if img.any() or time.time() > deadline:
            return img
        time.sleep(0.2)


# ------------------------------------------------------------------------------------------------- the tests
def test_camera_identifies_itself(hw):
    assert isinstance(hw.name, str) and hw.name
    assert int(hw.width) > 0 and int(hw.height) > 0
    assert isinstance(hw.Shutters, dict) and isinstance(hw.Modes, dict)


def test_settings_can_be_read(hw):
    for name in ("getExptime", "getFps", "getGain", "getTemp", "getTempSetpoint", "getRoi", "getShutter"):
        getter = getattr(hw, name, None)
        if getter is not None:
            getter()                       # must not raise; the value is whatever the camera reports


def test_start_and_stop_streaming(hw):
    hw.Start()
    time.sleep(0.5)
    hw.Stop()


def test_a_frame_arrives_with_the_advertised_size(hw):
    hw.Start()
    try:
        img = grab(hw)
    finally:
        hw.Stop()
    assert img.ndim == 2
    assert img.shape == (int(hw.height), int(hw.width))
    assert np.issubdtype(img.dtype, np.number)


def test_several_frames_can_be_collected(hw):
    hw.Start()
    try:
        grab(hw)
        stack = np.asarray(hw.getImages(3))
    finally:
        hw.Stop()
    assert stack.shape == (3, int(hw.height), int(hw.width))


def test_exposure_time_can_be_changed_and_restored(hw):
    original = number(hw.getExptime())
    if original is None or original <= 0:
        pytest.skip(f"exposure time not readable as a number ({hw.getExptime()!r})")
    target = original * 2 if original * 2 < 1000 else original / 2
    try:
        hw.setExptime(target)
        assert number(hw.getExptime()) == pytest.approx(target, rel=0.1)
    finally:
        hw.setExptime(original)
    assert number(hw.getExptime()) == pytest.approx(original, rel=0.1)
