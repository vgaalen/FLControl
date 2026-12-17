"""
QHY camera (``qhy.QhyCam``, a ctypes wrapper around ``qhyccd.dll``) against ``fakes.FakeQhyDll``.

The DLL only loads on Windows with the vendor driver; the fake implements the exports the class calls, so connection,
parameter scaling, ROI handling and frame decoding are all exercised without a camera.
"""
import sys

import numpy as np
import pytest


def control(name):
    return sys.modules["qhy"].CONTROL_ID[name].value


@pytest.fixture
def cam(qhy):
    """A connected QhyCam on a small ROI (so frames stay small but large enough for getImage's debug print)."""
    camera, dll = qhy(chip=(400, 300))
    camera.setRoi("0,0,200,150")
    dll.calls.clear()
    return camera, dll


# ------------------------------------------------------------------------------------------------ connect
def test_connect_scans_opens_and_initialises(qhy):
    camera, dll = qhy(chip=(400, 300), ids=(b"QHY600-fake",))
    names = [c[0] for c in dll.calls]
    for expected in ("InitQHYCCDResource", "ScanQHYCCD", "GetQHYCCDId", "OpenQHYCCD", "SetQHYCCDReadMode",
                     "SetQHYCCDStreamMode", "InitQHYCCD", "GetQHYCCDChipInfo"):
        assert expected in names, expected
    assert names.index("OpenQHYCCD") < names.index("InitQHYCCD")
    assert camera.name == "QHY600-fake"
    assert camera.camhandle == 0x1234


def test_connect_sets_sensible_startup_parameters(qhy):
    _, dll = qhy(chip=(400, 300))
    assert dll.params[control("CONTROL_TRANSFERBIT")] == 16.0          # 16-bit data
    assert dll.params[control("CONTROL_EXPOSURE")] == 100000.0         # 100 ms
    assert dll.params[control("CONTROL_GAIN")] == 50.0
    assert dll.params[control("CONTROL_OFFSET")] == 80.0
    assert dll.params[control("CONTROL_USBTRAFFIC")] == 0.0
    assert dll.called("SetQHYCCDDebayerOnOff")[0][1] is False         # raw sensor data, no colour conversion


def test_connect_declares_ctypes_signatures(qhy):
    _, dll = qhy()
    for name in ("GetQHYCCDId", "OpenQHYCCD", "InitQHYCCD", "GetQHYCCDChipInfo", "GetQHYCCDParam",
                 "SetQHYCCDParam", "SetQHYCCDResolution", "GetQHYCCDSingleFrame", "ExpQHYCCDSingleFrame"):
        assert dll.funcs[name].argtypes, f"{name} has no argtypes: ctypes would pass wrong-sized arguments"
    import ctypes
    assert dll.funcs["OpenQHYCCD"].restype is ctypes.c_void_p          # handles are pointers, not 32-bit ints
    assert dll.funcs["GetQHYCCDParam"].restype is ctypes.c_double


def test_connect_uses_the_first_camera_that_opens(qhy):
    camera, _ = qhy(ids=(b"first-camera", b"second-camera"))
    assert camera.name == "first-camera"


def test_connect_skips_cameras_that_fail_to_open(qhy):
    camera, dll = qhy(ids=(b"busy-camera", b"free-camera"), open_queue=[0, 0x55])   # handle 0 = could not open
    assert camera.name == "free-camera"
    assert camera.camhandle == 0x55
    assert len(dll.called("OpenQHYCCD")) == 2


def test_default_roi_is_a_centre_crop(qhy):
    camera, dll = qhy(chip=(6000, 4000))
    assert camera.roi == [3000, 2750, 3000, 2500]
    assert (camera.width, camera.height) == (3000, 2500)
    assert dll.resolution == (3000, 2750, 3000, 2500)


def test_without_a_camera_connecting_fails(qhy):
    with pytest.raises(AttributeError):       # camhandle is never assigned: no camera attached
        qhy(ids=())


# -------------------------------------------------------------------------------------------------- frames
def test_get_image_decodes_the_16_bit_frame(cam):
    camera, dll = cam
    dll.frame_value = 4321
    img = camera.getImage()
    assert img.shape == (150, 200) and img.dtype == np.uint16
    np.testing.assert_array_equal(img, dll.last_frame)
    assert img[0, 0] == 1234 and img[10, 10] == 4321


def test_get_image_starts_an_exposure_before_reading_out(cam):
    camera, dll = cam
    camera.getImage()
    names = [c[0] for c in dll.calls]
    assert names.index("ExpQHYCCDSingleFrame") < names.index("GetQHYCCDSingleFrame")


def test_get_images_stacks_frames(cam):
    camera, _ = cam
    stack = camera.getImages(3)
    assert stack.shape == (3, 150, 200)
    assert (stack[:, 10, 10] == 7).all()


def test_get_image_works_for_a_small_roi(qhy):
    camera, _ = qhy(chip=(400, 300))
    camera.setRoi("0,0,40,30")
    camera.getImage()


# -------------------------------------------------------------------------------------------------- settings
def test_exposure_is_milliseconds_for_the_user_and_microseconds_for_the_sdk(cam):
    camera, dll = cam
    assert camera.setExptime(25) is True
    assert dll.params[control("CONTROL_EXPOSURE")] == 25000.0
    assert camera.getExptime() == 25.0


def test_gain_roundtrip(cam):
    camera, dll = cam
    assert camera.setGain("12.5") is True
    assert dll.params[control("CONTROL_GAIN")] == 12.5
    assert camera.getGain() == 12.5


def test_fps_and_temperature_are_read_from_their_controls(cam):
    camera, dll = cam
    dll.params[control("CONTROL_SPEED")] = 2.0
    dll.params[control("CONTROL_CURTEMP")] = -5.5
    assert camera.getFps() == 2.0
    assert camera.getTemp() == -5.5
    assert camera.setFps(1) is True and dll.params[control("CONTROL_SPEED")] == 1.0


@pytest.mark.parametrize("call", [lambda c: c.setExptime(10), lambda c: c.setGain(5), lambda c: c.setFps(3)])
def test_rejected_settings_return_false(cam, call):
    camera, dll = cam
    dll.fail_set = True
    assert call(camera) is False


def test_unsupported_features_are_reported_not_raised(cam, capsys):
    camera, dll = cam
    assert camera.setTemp(-10) is False
    assert camera.setMode("x") is False
    assert not camera.setShutter("x")
    assert camera.getShutter() == "Not Supported" and camera.getMode() == "Not Supported"
    assert camera.getTempSetpoint().strip() == ""
    assert "not supported" in capsys.readouterr().out
    assert camera.Shutters == {"N/A": 0} and camera.Modes == {"N/A": 0}


def test_start_stop_shutdown_do_not_touch_the_driver(cam):
    camera, dll = cam
    camera.Start(), camera.Stop(), camera.shutdown()
    assert dll.calls == []


# ------------------------------------------------------------------------------------------------------ ROI
def test_set_roi_four_values(cam):
    camera, dll = cam
    assert camera.setRoi("10,20,100,80") is True
    assert dll.called("SetQHYCCDResolution")[-1][1:] == (10, 20, 100, 80)
    assert (camera.width, camera.height) == (100, 80)
    assert camera.getRoi() == [10, 20, 100, 80]


@pytest.mark.parametrize("bins, control_name", [((1, 1), "CAM_BIN1X1MODE"), ((2, 2), "CAM_BIN2X2MODE"),
                                                ((3, 3), "CAM_BIN3X3MODE"), ((4, 4), "CAM_BIN4X4MODE")])
def test_set_roi_with_binning_selects_the_bin_mode(cam, bins, control_name):
    camera, dll = cam
    camera.setRoi("0,0,100,80,%d,%d" % bins)
    assert dll.params[control(control_name)] == 1                       # True
    assert dll.called("SetQHYCCDResolution")[-1][1:] == (0, 0, 100, 80)


def test_set_roi_with_unsupported_binning_keeps_the_window(cam):
    camera, dll = cam
    camera.setRoi("0,0,100,80,2,3")
    assert not any(k in dll.params for k in map(control, ("CAM_BIN1X1MODE", "CAM_BIN2X2MODE")))
    assert camera.getRoi() == [0, 0, 100, 80]


def test_set_roi_zero_goes_back_to_the_full_chip(cam):
    camera, _ = cam
    camera.setRoi("0")
    assert camera.getRoi() is False
    assert (camera.width, camera.height) == (400, 300)


def test_set_roi_zero_requests_the_full_chip_from_the_driver(cam):
    camera, dll = cam
    camera.setRoi("0")
    assert dll.called("SetQHYCCDResolution")[-1][1:] == (0, 0, 400, 300)
