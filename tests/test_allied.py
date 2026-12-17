"""
Allied Vision camera (``allied.AlliedCam``, built on the ``vmbpy`` SDK) against ``fakes.FakeVmbCamera``.

The camera object is created by the launcher (it needs the open Vimba system and camera contexts) and handed to
``cameras.Start("Allied", interface, cam)``; the fake stands in for that camera.
"""
import numpy as np
import pytest

import cameras


@pytest.fixture
def cam(allied):
    camera, vmb_cam = allied(width=8, height=6, exposure_us=10000.0, fps=20.0)
    return camera, vmb_cam


def test_dimensions_and_name_come_from_the_camera(cam):
    camera, _ = cam
    assert (camera.width, camera.height) == (8, 6)
    assert "Allied" in camera.name
    assert camera.Shutters == {"N/A": 0} and camera.Modes == {"N/A": 0}


def test_features_are_found_by_name(cam):
    camera, vmb = cam
    assert camera.exptime is vmb.feature("ExposureTime")
    assert camera.fps is vmb.feature("AcquisitionFrameRate")
    assert camera.gain is vmb.feature("Gain") and camera.gain2 is vmb.feature("SensorGain")
    assert camera.temp is vmb.feature("DeviceTemperature")
    assert camera.temp_setpoint is vmb.feature("SensorTemperatureTargetSetpoint")


def test_launcher_dispatch_builds_an_allied_cam(allied):
    # cameras.Start("Allied", interface, cam) is how AlignmentViewer creates it
    _, vmb_cam = allied()
    built = cameras.Start("Allied", interface=object(), cam=vmb_cam)
    assert type(built).__name__ == "AlliedCam" and built.cam is vmb_cam


# ---------------------------------------------------------------------------------------------- readings
def test_exposure_is_reported_in_milliseconds(cam):
    camera, _ = cam
    assert camera.getExptime() == 10.0            # the camera works in microseconds


def test_temperature_gain_and_fps_readings(cam):
    camera, _ = cam
    assert camera.getTemp() == 31.5
    assert camera.getTempSetpoint() == "25.0"
    assert camera.getGain() == "3.0 dB"
    assert camera.getFps() == 20.0


def test_unsupported_readings_return_none(cam):
    camera, _ = cam
    assert camera.getRoi() is None and camera.getShutter() is None and camera.getMode() is None


# ---------------------------------------------------------------------------------------------- settings
def test_set_exposure_converts_ms_to_us(cam):
    camera, vmb = cam
    camera.setExptime(30)                          # 30 ms is well inside the 50 ms frame period at 20 Hz
    assert vmb.feature("ExposureTime").sets == [30000.0]
    assert vmb.feature("AcquisitionFrameRate").sets == []


def test_long_exposure_lowers_the_frame_rate_first(cam):
    camera, vmb = cam
    camera.setExptime(200)                         # longer than 1/20 s
    assert vmb.feature("AcquisitionFrameRate").sets == [5.0]
    assert vmb.feature("ExposureTime").sets == [200000.0]


def test_set_gain_and_fps(cam):
    camera, vmb = cam
    camera.setGain("6")
    camera.setFps("12.5")
    assert vmb.feature("Gain").sets == [6.0]
    assert vmb.feature("AcquisitionFrameRate").sets == [12.5]


def test_unsupported_setters_do_nothing(cam):
    camera, vmb = cam
    for setter, arg in (("setTemp", 0), ("setRoi", "0"), ("setMode", "x"), ("setShutter", "x")):
        assert getattr(camera, setter)(arg) is None
    assert all(not f.sets for f in vmb.features)


# --------------------------------------------------------------------------------------------------- frames
def test_get_image_decodes_a_16_bit_frame(cam):
    camera, vmb = cam
    img = camera.getImage()
    assert img.shape == (6, 8) and img.dtype == np.uint16
    np.testing.assert_array_equal(img, vmb.frame)


def test_get_image_timeout_follows_the_exposure(cam):
    camera, vmb = cam
    camera.getImage()
    assert vmb.timeouts[-1] == int(np.ceil(2.5 * 10000)) + 500       # default guess before an exposure was read
    camera.getExptime()                                              # now 10 ms known
    camera.getImage()
    assert vmb.timeouts[-1] == 25 + 500


def test_get_images_stacks_frames(cam):
    camera, vmb = cam
    stack = camera.getImages(4)
    assert stack.shape == (4, 6, 8)
    np.testing.assert_array_equal(stack[3], vmb.frame)


def test_frame_handler_requeues_and_stores_the_frame(cam):
    camera, vmb = cam
    import fakes
    frame = fakes._Frame(vmb.frame.tobytes())
    camera.frame_handler(vmb, vmb.stream, frame)
    assert vmb.queued == [frame]
    np.testing.assert_array_equal(camera.frame, vmb.frame)


# ---------------------------------------------------------------------------------------------- start/stop
def test_start_adjusts_the_gige_packet_size_and_waits_for_it(cam):
    camera, vmb = cam
    camera.Start()
    assert vmb.stream.GVSPAdjustPacketSize.runs == 1
    assert vmb.stream.GVSPAdjustPacketSize._polls >= 2          # waited until is_done()


def test_stop_stops_streaming(cam):
    camera, vmb = cam
    camera.Stop()
    assert vmb.stopped == 1


def test_shutdown_is_a_noop(cam):
    camera, vmb = cam
    assert camera.shutdown() is None
