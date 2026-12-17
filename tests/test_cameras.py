"""``cameras.py``: the demo and template cameras and the ``cameras.Start`` factory used by AlignmentViewer."""
import numpy as np
import pytest

import cameras
import fitting


# ---------------------------------------------------------------------------------------------- DemoCam
def test_demo_cam_geometry_and_option_tables():
    cam = cameras.DemoCam()
    assert (cam.width, cam.height) == (100, 100)
    assert cam.Shutters == {"N/A": 0} and cam.Modes == {"N/A": 0}


def test_demo_cam_image_is_a_gaussian_spot_at_the_advertised_position():
    cam = cameras.DemoCam()
    cam.spot_x, cam.spot_y = 30.0, 60.0
    img = cam.getImage()
    assert img.shape == (100, 100)
    assert np.unravel_index(np.argmax(img), img.shape) == (60, 30)       # (row, column) = (y, x)
    assert img.max() == pytest.approx(10.0)
    assert img[60, 30] > img[60, 40] > img[60, 60]                        # falls off with distance


def test_demo_cam_spot_is_found_by_the_fitting_code():
    cam = cameras.DemoCam()
    y, x = fitting.com(cam.getImage())
    assert (y, x) == (pytest.approx(cam.spot_y, abs=0.1), pytest.approx(cam.spot_x, abs=0.1))


def test_demo_cam_spot_position_is_random_per_camera():
    assert len({round(cameras.DemoCam().spot_x, 6) for _ in range(5)}) > 1


def test_demo_cam_readings_and_setters():
    cam = cameras.DemoCam()
    for getter in ("getFps", "getExptime", "getGain", "getTemp", "getRoi", "getShutter", "getHdr"):
        assert getattr(cam, getter)() == "DEMO"
    for setter in ("setFps", "setExptime", "setGain", "setTemp", "setRoi", "setHdr", "setShutter"):
        assert getattr(cam, setter)(1) is True
    assert cam.Start() is None and cam.Stop() is None and cam.shutdown() is None


def test_demo_cam_set_fps_announces_the_value(capsys):
    cameras.DemoCam().setFps("12")
    assert "12.0" in capsys.readouterr().out


# -------------------------------------------------------------------------------------------- CamTemplate
def test_template_is_a_do_nothing_camera_with_the_full_interface():
    cam = cameras.CamTemplate()
    assert (cam.width, cam.height) == (0, 0)
    for name in ("Start", "Stop", "shutdown", "getImage", "getFps", "getExptime", "getGain", "getTemp",
                 "getTempSetpoint", "getRoi", "getShutter", "getHdr", "setFps", "setExptime", "setGain",
                 "setTemp", "setRoi", "setHdr", "setShutter"):
        assert getattr(cam, name)(*([1] if name.startswith("set") else [])) is None, name


# ------------------------------------------------------------------------------------------ Start factory
def test_start_demo():
    assert isinstance(cameras.Start("Demo"), cameras.DemoCam)


def test_start_rejects_unknown_types():
    with pytest.raises(Exception, match="Invalid input"):
        cameras.Start("Webcam")


def test_start_fli_asks_which_camera_and_builds_it(fli, monkeypatch):
    _, sdk = fli("cred2")
    monkeypatch.setattr("builtins.input", lambda *a: "0")
    cam = cameras.Start("FLI")
    assert type(cam).__name__ == "Cred2" and cam.name == "fake-cam-0"


def test_start_qhy_builds_the_ctypes_camera(qhy):
    qhy()                                           # installs the fake DLL and module
    cam = cameras.Start("QHY")
    assert type(cam).__name__ == "QhyCam" and cam.name == "QHY-FAKE-0"


def test_start_allied_wraps_the_camera_it_is_given(allied):
    _, vmb_cam = allied()
    interface = object()
    cam = cameras.Start("Allied", interface=interface, cam=vmb_cam)
    assert cam.interface is interface and cam.cam is vmb_cam


def test_start_error_message_matches_the_literal_choices():
    # the Literal in the signature is the documentation of valid types
    import typing
    literal = typing.get_type_hints(cameras.Start)["interface_type"]
    assert set(typing.get_args(literal)) == {"Demo", "FLI", "QHY", "Allied", "PI", "PI-pylablib"}
