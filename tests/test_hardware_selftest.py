"""
The hardware tests are only useful if they are right, and a real camera is a poor place to find out they are not.

Here the bodies of ``test_hardware.py`` and its ``connect_*`` helpers run against the fake SDKs, so a mistake in them
(wrong attribute, wrong unit, a call the camera class does not have) shows up without any hardware.
"""
import contextlib

import numpy as np
import pytest

import fakes
import test_hardware as hwtests          # imported as a module so pytest does not collect its tests here

BODIES = [hwtests.test_camera_identifies_itself, hwtests.test_settings_can_be_read,
          hwtests.test_start_and_stop_streaming, hwtests.test_a_frame_arrives_with_the_advertised_size,
          hwtests.test_several_frames_can_be_collected, hwtests.test_exposure_time_can_be_changed_and_restored]


@pytest.fixture
def stack():
    with contextlib.ExitStack() as s:
        yield s


def connect_fake(kind, fli, qhy, allied, stack):
    """Connect through the same helper the hardware tests use, but to a fake SDK."""
    if kind == "qhy":
        qhy()                                   # puts the fake DLL and module in place
        return hwtests.connect_qhy(stack)
    if kind == "allied":
        allied()
        return hwtests.connect_allied(stack)
    _, sdk = fli("cred2" if kind == "fli-cred2" else "cblue")
    state = {"tint": 10.0}                      # make the exposure time stateful so the round trip is real
    ns, get, put = ((sdk.FliCredTwo, "GetTint", "SetTint") if kind == "fli-cred2"
                    else (sdk.FliCblueSfnc, "GetExposureTime", "SetExposureTime"))
    ns.returns[get] = lambda ctx: (True, state["tint"])
    ns.returns[put] = lambda ctx, v: state.update(tint=v) or True
    return hwtests.connect_fli(stack)


@pytest.mark.parametrize("kind", ["qhy", "allied", "fli-cred2", "fli-cblue"])
def test_hardware_test_bodies_pass_against_a_fake_camera(kind, fli, qhy, allied, stack):
    cam = connect_fake(kind, fli, qhy, allied, stack)
    for body in BODIES:
        body(cam)


# ------------------------------------------------------------------------------------------- helpers
@pytest.mark.parametrize("reading, expected", [
    (12.5, 12.5), ((True, 3.0), 3.0), ("1.5 dB", 1.5), ("-19.9, 1", -19.9), (None, None), ("n/a", None),
    ([True, [1, 2]], None),
])
def test_number_extracts_a_float_from_camera_readings(reading, expected):
    assert hwtests.number(reading) == expected


def test_grab_waits_for_the_first_nonzero_frame(monkeypatch):
    frames = iter([np.zeros((2, 2)), np.zeros((2, 2)), np.ones((2, 2))])
    cam = type("C", (), {"getImage": lambda self: next(frames)})()
    monkeypatch.setattr(hwtests.time, "sleep", lambda s: None)
    assert hwtests.grab(cam).all()


def test_grab_gives_up_after_the_timeout(monkeypatch):
    cam = type("C", (), {"getImage": lambda self: np.zeros((2, 2))})()
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(hwtests.time, "time", lambda: next(clock))
    monkeypatch.setattr(hwtests.time, "sleep", lambda s: None)
    assert not hwtests.grab(cam, timeout=15).any()


# ---------------------------------------------------------------------------------- unavailable devices
@pytest.mark.parametrize("connect, blocked", [
    (hwtests.connect_fli, {"first_light.FliSdk_V2": None}),
    (hwtests.connect_qhy, {"qhy": None}),
    (hwtests.connect_allied, {"vmbpy": None}),
])
def test_connect_helpers_report_a_missing_sdk_as_unavailable(connect, blocked, stack, fake_modules):
    # a None entry in sys.modules makes the import fail, whatever is installed on this machine
    fake_modules(blocked, purge=("first_light", "qhy", "allied"))
    with pytest.raises(hwtests.Unavailable):
        connect(stack)


def test_connect_fli_without_a_camera_is_unavailable(fli, stack):
    fli("cred2", cameras=())
    with pytest.raises(hwtests.Unavailable, match="no First Light camera"):
        hwtests.connect_fli(stack)


def test_connect_qhy_without_a_camera_is_unavailable(qhy, stack, monkeypatch):
    import ctypes
    qhy()                                       # fake modules in place
    monkeypatch.setattr(ctypes.cdll, "LoadLibrary", lambda path: fakes.FakeQhyDll(ids=()))
    with pytest.raises(hwtests.Unavailable, match="no QHY camera"):
        hwtests.connect_qhy(stack)


def test_connect_allied_without_a_camera_is_unavailable(fake_modules, stack):
    fake_modules({"vmbpy": fakes.make_vmbpy([])})
    with pytest.raises(hwtests.Unavailable, match="no Allied"):
        hwtests.connect_allied(stack)


def test_connect_picam_without_the_sdk_is_unavailable(stack, monkeypatch):
    monkeypatch.setenv("PICAM_LIBRARY", "/nonexistent/libpicam.so")
    with pytest.raises(hwtests.Unavailable, match="PICam library not found"):
        hwtests.connect_picam(stack)
