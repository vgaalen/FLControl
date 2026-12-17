"""
``picam.ctypes_cam.PiCam`` (the repository's own ctypes interface to Princeton Instruments cameras) with its PICam
function layer replaced by ``FakePicam``.

The class is imported against the mock ``libpicam`` (only so the module can load); every ``Picam_*`` function it uses is
then swapped for a fake with a little state, so the logic of ``PiCam`` itself is exercised: connection and demo
fallback, option tables, unit handling, the acquisition thread, ROI conversion and shutdown.
"""
import ctypes
import sys
import time
import types

import numpy as np
import pytest


class FakePicam:
    """State plus the ``Picam_*`` functions PiCam calls. ``module`` is picam.ctypes_cam."""

    def __init__(self, module, cameras=1, width=6, height=4):
        self.m, self.cameras, self.width, self.height = module, cameras, width, height
        self.log, self.ints, self.floats = [], {}, {}
        m = module
        self.ints.update({
            m.PicamParameter_ActiveWidth: width, m.PicamParameter_ActiveHeight: height,
            m.PicamParameter_ReadoutStride: width * height * 2,
            m.PicamParameter_AdcAnalogGain: 2, m.PicamParameter_ReadoutControlMode: 1,
            m.PicamParameter_AdcQuality: 3, m.PicamParameter_SensorTemperatureStatus: 2,
        })
        self.floats.update({
            m.PicamParameter_ExposureTime: 100.0, m.PicamParameter_FrameRateCalculation: 9.5,
            m.PicamParameter_SensorTemperatureReading: -19.9, m.PicamParameter_SensorTemperatureSetPoint: -20.0,
        })
        self.frame = np.arange(width * height, dtype=np.uint16).reshape(height, width) + 300
        self._buffer = (ctypes.c_uint16 * (width * height)).from_buffer_copy(self.frame.tobytes())
        self.acquisitions = 0
        self.enum_strings = {m.PicamParameter_AdcAnalogGain: {1: "Low", 2: "Medium", 3: "High"},
                             m.PicamParameter_ReadoutControlMode: {1: "Full Frame", 2: "Rolling Shutter"},
                             m.PicamParameter_AdcQuality: {3: "Low Noise", 4: "High Speed"}}
        self.constraints = {m.PicamParameter_AdcQuality: ([3, 4], ["Low Noise", "High Speed"]),
                            m.PicamParameter_ReadoutControlMode: ([1, 2], ["Full Frame", "Rolling Shutter"]),
                            m.PicamParameter_AdcAnalogGain: ([1, 2, 3], ["Low", "Medium", "High"])}

    def install(self, monkeypatch):
        for name in dir(self):
            if name.startswith("Picam_"):
                monkeypatch.setattr(self.m, name, getattr(self, name))
        monkeypatch.setattr(self.m, "sleep", lambda s: None)       # shutdown() waits for the readout timeout

    @staticmethod
    def _key(parameter):
        return getattr(parameter, "value", parameter)

    # ---- library / camera
    def Picam_InitializeLibrary(self):
        self.log.append("init")

    def Picam_UninitializeLibrary(self):
        self.log.append("uninit")

    def Picam_GetAvailableCameraIDs(self):
        return None, types.SimpleNamespace(value=self.cameras)

    def Picam_ConnectDemoCamera(self, model, serial):
        self.log.append(("demo", model.value, serial.value))
        self.cameras = 1
        return 0

    def Picam_OpenFirstCamera(self):
        return "camera-handle"

    def Picam_GetCameraID(self, camera):
        return types.SimpleNamespace(model=14, computer_interface=2, sensor_name=b"E2V", serial_number=b"1234")

    def Picam_IsCameraConnected(self, camera):
        return True

    # ---- parameters
    def Picam_GetParameterIntegerValue(self, camera, parameter):
        return self.ints[self._key(parameter)]

    def Picam_SetParameterIntegerValue(self, camera, parameter, value):
        self.ints[self._key(parameter)] = value
        self.log.append(("set_int", self._key(parameter), value))
        return 0

    def Picam_GetParameterFloatingPointValue(self, camera, parameter):
        return self.floats[self._key(parameter)]

    def Picam_SetParameterFloatingPointValue(self, camera, parameter, value):
        self.floats[self._key(parameter)] = value.value
        self.log.append(("set_float", self._key(parameter), value.value))
        return 0

    def Picam_GetParameterCollectionConstraint(self, camera, parameter, level=3):
        return self.constraints[self._key(parameter)]

    def Picam_GetEnumerationString(self, camera, parameter, value, size=1000):
        return self.enum_strings[self._key(parameter)][value]

    def Picam_GetParameterRoisValue(self, camera, parameter, num=4):
        return types.SimpleNamespace(roi_array=types.SimpleNamespace(contents=object()))

    def Picam_SetParameterRoisValue(self, camera, parameter, value):
        roi = value._obj.roi_array.contents
        self.log.append(("roi", roi.x, roi.width, roi.x_binning, roi.y, roi.height, roi.y_binning))
        return 0

    def Picam_CommitParameters(self, camera, failed, count):
        self.log.append("commit")
        return 0

    def Picam_Acquire(self, camera, count, timeout, available, errors):
        self.acquisitions += 1
        available._obj.initial_readout = ctypes.addressof(self._buffer)
        time.sleep(0.001)
        return 0


@pytest.fixture
def picam_cam(mock_lib, fake_modules, monkeypatch):
    """``picam_cam(cameras=1)`` -> (PiCam instance, FakePicam)."""
    created = []

    def make(**kwargs):
        monkeypatch.setenv("PICAM_LIBRARY", str(mock_lib))
        fake_modules({}, purge=("picam",))
        import picam.ctypes_cam as module
        fake = FakePicam(module, **kwargs)
        fake.install(monkeypatch)
        cam = module.PiCam()
        created.append(cam)
        return cam, fake

    yield make
    for cam in created:
        cam.capture_status = False
        cam.running = False
        time.sleep(0.02)


def wait_for(predicate, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# ------------------------------------------------------------------------------------------------ connect
def test_connect_reads_identity_and_sensor_size(picam_cam):
    cam, fake = picam_cam(width=6, height=4)
    assert cam.name == "PICAM - 14"
    assert (cam.width, cam.height) == (6, 4)
    assert cam.latest_frame.shape == (4, 6)
    assert "init" in fake.log


def test_connect_builds_option_tables(picam_cam):
    cam, _ = picam_cam()
    assert cam.Modes == {"Low Noise": 3, "High Speed": 4}
    assert cam.Shutters == {"Full Frame": 1, "Rolling Shutter": 2}
    assert cam.Gains == {"Low": 1, "Medium": 2, "High": 3}


def test_without_a_camera_a_demo_camera_is_connected(picam_cam):
    cam, fake = picam_cam(cameras=0)
    demo = [e for e in fake.log if isinstance(e, tuple) and e[0] == "demo"]
    assert demo and demo[0][2] == b"Demo Cam 1"


def test_with_a_camera_no_demo_camera_is_connected(picam_cam):
    _, fake = picam_cam(cameras=1)
    assert not [e for e in fake.log if isinstance(e, tuple) and e[0] == "demo"]


# ------------------------------------------------------------------------------------------------ readings
def test_readings(picam_cam):
    cam, _ = picam_cam()
    assert cam.getExptime() == 100.0
    assert cam.getFps() == 9.5
    assert cam.getTempSetpoint() == -20.0
    assert cam.getTemp() == "-19.9, 2"
    assert cam.getGain() == "Medium, 2"
    assert cam.getShutter() == "Full Frame, 1"
    assert cam.getMode() == "Low Noise, 3"
    assert cam.getRoi() == "?"
    assert cam.getHdr() is None


# ------------------------------------------------------------------------------------------------ settings
def test_set_exposure_updates_the_camera_and_the_readout_timeout(picam_cam):
    cam, fake = picam_cam()
    cam.setExptime(250)
    assert fake.floats[fake.m.PicamParameter_ExposureTime] == 250.0
    assert cam.exptime == 250
    assert cam.readout_time_out.value == 1250                     # exposure + 1 s of slack


def test_changing_the_exposure_stops_a_running_acquisition(picam_cam):
    cam, _ = picam_cam()
    cam.Start()
    assert cam.capture_status
    cam.setExptime(50)
    assert not cam.capture_status


def test_gain_shutter_and_mode_are_set_by_name(picam_cam):
    cam, fake = picam_cam()
    cam.setGain("High")
    cam.setShutter("Rolling Shutter")
    cam.setMode("High Speed")
    m = fake.m
    assert fake.ints[m.PicamParameter_AdcAnalogGain] == 3
    assert fake.ints[m.PicamParameter_ReadoutControlMode] == 2
    assert fake.ints[m.PicamParameter_AdcQuality] == 4


@pytest.mark.parametrize("call", [lambda c: c.setGain("Ultra"), lambda c: c.setShutter("Global"),
                                  lambda c: c.setMode("Fast")])
def test_unknown_option_names_raise_key_error(picam_cam, call):
    cam, _ = picam_cam()
    with pytest.raises(KeyError):
        call(cam)


def test_set_temperature(picam_cam):
    cam, fake = picam_cam()
    cam.setTemp("-30")
    assert fake.floats[fake.m.PicamParameter_SensorTemperatureSetPoint] == -30.0


def test_set_fps_is_not_supported(picam_cam, capsys):
    cam, _ = picam_cam()
    cam.setFps(10)
    assert "not settable" in capsys.readouterr().out
    assert cam.setHdr("x") is None


def test_roi_string_is_sent_as_x_y_width_height_and_binning(picam_cam):
    cam, fake = picam_cam()
    cam.setRoi("10,20,100,80,2,4")
    roi = [e for e in fake.log if isinstance(e, tuple) and e[0] == "roi"][-1]
    # PicamRoi order is x, width, x_binning, y, height, y_binning
    assert roi[1:] == (10, 100, 2, 20, 80, 4)


# ------------------------------------------------------------------------------------------------- frames
def test_acquisition_thread_delivers_frames(picam_cam):
    cam, fake = picam_cam()
    cam.Start()
    assert wait_for(lambda: cam.latest_frame.any())
    cam.Stop()
    np.testing.assert_array_equal(cam.latest_frame, fake.frame)
    assert "commit" in fake.log                       # parameters committed before acquiring
    np.testing.assert_array_equal(cam.getImage(), fake.frame)


def test_stop_ends_the_acquisition_loop(picam_cam):
    cam, fake = picam_cam()
    cam.Start()
    assert wait_for(lambda: fake.acquisitions > 0)
    cam.Stop()
    time.sleep(0.05)
    n = fake.acquisitions
    time.sleep(0.05)
    assert fake.acquisitions == n


def test_get_images_keeps_the_16_bit_values(picam_cam):
    cam, fake = picam_cam()
    cam.latest_frame = fake.frame
    stack = cam.getImages(2)
    np.testing.assert_array_equal(stack[0], fake.frame)


def test_get_images_shape(picam_cam):
    cam, _ = picam_cam(width=6, height=4)
    assert cam.getImages(3).shape == (3, 4, 6)


def test_shutdown_stops_and_releases_the_library(picam_cam):
    cam, fake = picam_cam()
    cam.Start()
    cam.shutdown()
    assert not cam.capture_status and not cam.running
    assert fake.log[-1] == "uninit"
