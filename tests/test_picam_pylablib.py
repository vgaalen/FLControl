"""
Camera-free tests for the pylablib Picam camera (``picam.pylablib_cam.PiLabCam``) and for offering both Picam
interfaces (ctypes and pylablib) as separate camera types in the two launchers.

``FakeCam`` stands in for pylablib's ``PicamCamera``; it implements the methods PiLabCam uses and records every call.
"""
import collections
import sys
import time
import types

import numpy as np
import pytest

import cameras
import mappings
from picam import pylablib_cam as picam_pylablib
from picam.pylablib_cam import PiLabCam

Info = collections.namedtuple("Info", "name serial_number model interface")
Attr = collections.namedtuple("Attr", "values")


class FakeCam:
    """Minimal stand-in for pylablib.devices.PrincetonInstruments.PicamCamera."""

    def __init__(self, frame_delay=0.002, fail_waits=0):
        self.calls = []
        self.values = {
            "Exposure Time": 100.0, "Frame Rate Calculation": 9.5, "Sensor Temperature Reading": -19.9,
            "Sensor Temperature Status": "Locked", "Sensor Temperature Set Point": -20.0,
            "ADC Quality": "Low Noise", "Readout Control Mode": "Full Frame", "ADC Analog Gain": "Low",
        }
        self.options = {
            "ADC Quality": ["Low Noise", "High Speed"],
            "Readout Control Mode": ["Full Frame", "Rolling Shutter"],
            "ADC Analog Gain": ["Low", "Medium", "High"],
        }
        self.roi = (0, 40, 0, 30, 1, 1)
        self.running = False
        self.opened = True
        self.frame_delay = frame_delay
        self.fail_waits = fail_waits
        self.counter = 0

    # connection / info
    def get_device_info(self):
        return Info("Sensor", "1234", "PIXIS: 400BR", "USB 2.0")

    def is_opened(self):
        return self.opened

    def close(self):
        self.calls.append("close")
        self.opened = False

    # attributes
    def get_attribute(self, name):
        return Attr(self.options[name])

    def get_attribute_value(self, name):
        return self.values[name]

    def set_attribute_value(self, name, value):
        assert not self.running, "settings must not change while acquiring"
        self.calls.append(("set", name, value))
        self.values[name] = value

    # ROI
    def get_data_dimensions(self):
        hs, he, vs, ve, hb, vb = self.roi
        return (he - hs) // hb, (ve - vs) // vb

    def get_roi(self):
        return self.roi

    def set_roi(self, *roi):
        assert not self.running
        self.calls.append(("roi",) + roi)
        self.roi = roi

    # acquisition
    def setup_acquisition(self, mode="sequence", nframes=100):
        self.calls.append(("setup", mode))

    def start_acquisition(self):
        self.calls.append("start")
        self.running = True

    def stop_acquisition(self):
        self.calls.append("stop")
        self.running = False

    def acquisition_in_progress(self):
        return self.running

    def wait_for_frame(self, timeout=None):
        if self.fail_waits:
            self.fail_waits -= 1
            raise TimeoutError("no frame yet")
        time.sleep(self.frame_delay)

    def read_newest_image(self):
        self.counter += 1
        w, h = self.get_data_dimensions()
        return np.full((h, w), self.counter, dtype=np.uint16)


@pytest.fixture
def fake():
    return FakeCam()


@pytest.fixture
def cam(fake):
    c = PiLabCam(camera=fake)
    yield c
    c.shutdown()


# ---- identity and options ---------------------------------------------------------------------------------

def test_name_is_recognised_by_the_viewer(cam):
    # AlignmentViewer shows the gain drop-down only when 'PICAM' is in the name
    assert "PICAM" in cam.name and "pylablib" in cam.name and "1234" in cam.name


def test_option_dictionaries_match_ctypes_layout(cam):
    assert list(cam.Modes) == ["Low Noise", "High Speed"]
    assert list(cam.Shutters) == ["Full Frame", "Rolling Shutter"]
    assert list(cam.Gains) == ["Low", "Medium", "High"]


def test_frame_size_from_roi(cam):
    assert (cam.width, cam.height) == (40, 30)
    assert cam.getImage().shape == (30, 40)


# ---- getters ----------------------------------------------------------------------------------------------

def test_getters(cam):
    assert cam.getExptime() == 100.0
    assert cam.getFps() == 9.5
    assert cam.getGain() == "Low"
    assert cam.getTemp() == "-19.9, Locked"
    assert cam.getTempSetpoint() == -20.0
    assert cam.getShutter() == "Full Frame"
    assert cam.getMode() == "Low Noise"
    assert cam.getRoi() == "0,0,40,30,1,1"


# ---- setters ----------------------------------------------------------------------------------------------

def test_setters_write_the_right_attributes(cam, fake):
    cam.setExptime("250")
    cam.setTemp(-30)
    cam.setGain("High")
    cam.setMode("High Speed")
    cam.setShutter("Rolling Shutter")
    sets = [c[1:] for c in fake.calls if isinstance(c, tuple) and c[0] == "set"]
    assert sets == [("Exposure Time", 250.0), ("Sensor Temperature Set Point", -30.0), ("ADC Analog Gain", "High"),
                    ("ADC Quality", "High Speed"), ("Readout Control Mode", "Rolling Shutter")]
    assert cam.exptime == 250.0


@pytest.mark.parametrize("setter", ["setGain", "setMode", "setShutter"])
def test_invalid_option_is_rejected_without_touching_the_camera(cam, fake, setter):
    before = list(fake.calls)
    with pytest.raises(ValueError, match="Options are"):
        getattr(cam, setter)("does not exist")
    assert fake.calls == before


def test_roi_round_trip_and_new_frame_size(cam, fake):
    cam.setRoi("10,5,20,10,2,1")
    assert fake.roi == (10, 30, 5, 15, 2, 1)       # pylablib wants start/end, not width/height
    assert cam.getRoi() == "10,5,20,10,2,1"
    assert (cam.width, cam.height) == (10, 10)


def test_framerate_is_not_settable(cam, fake, capsys):
    cam.setFps(10)
    assert "not settable" in capsys.readouterr().out
    assert not any(isinstance(c, tuple) and c[0] == "set" for c in fake.calls)


# ---- acquisition ------------------------------------------------------------------------------------------

def wait_until(condition, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_start_delivers_frames_and_stop_ends_the_thread(cam, fake):
    cam.Start()
    assert wait_until(lambda: cam.getImage().max() > 1)
    thread = cam._thread
    cam.Stop()
    assert not thread.is_alive() and not fake.running and not cam.capture_status


def test_start_twice_runs_one_acquisition(cam, fake):
    cam.Start()
    thread = cam._thread
    cam.Start()
    assert fake.calls.count("start") == 1 and cam._thread is thread


def test_settings_pause_and_resume_a_running_acquisition(cam, fake):
    cam.Start()
    fake.calls.clear()
    cam.setExptime(50)      # FakeCam asserts that nothing is acquiring while the value is written
    assert fake.calls == ["stop", ("set", "Exposure Time", 50.0), ("setup", "sequence"), "start"]
    assert fake.running and cam.capture_status


def test_settings_do_not_start_a_stopped_camera(cam, fake):
    cam.setGain("Medium")
    assert not fake.running and "start" not in fake.calls


def test_loop_survives_wait_errors():
    fake = FakeCam(fail_waits=5)
    cam = PiLabCam(camera=fake)
    cam.Start()
    try:
        assert wait_until(lambda: cam.getImage().max() > 1)
    finally:
        cam.shutdown()


def test_getimages_returns_distinct_consecutive_frames(cam, fake):
    frames = cam.getImages(4)
    assert frames.shape == (4, 30, 40)
    assert len({int(f[0, 0]) for f in frames}) == 4
    assert not fake.running                      # was stopped before, is stopped after


def test_getimages_leaves_a_running_camera_running(cam, fake):
    cam.Start()
    cam.getImages(2)
    assert fake.running and cam.capture_status


def test_shutdown_closes_the_camera_once(fake):
    cam = PiLabCam(camera=fake)
    cam.Start()
    cam.shutdown()
    cam.shutdown()
    assert fake.calls.count("close") == 1 and not fake.running


# ---- finding the camera through pylablib (mock library, no hardware) ------------------------------------

@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs the Linux mock library")
def test_no_camera_gives_a_clear_error(run_py, mock_lib):
    res = run_py("from picam.pylablib_cam import PiLabCam; PiLabCam()",
                 env={"PICAM_LIBRARY": str(mock_lib), "MOCK_PICAM_NUM_CAMERAS": "0"})
    assert res.returncode != 0
    assert "ConnectionError" in res.stderr and "No Princeton Instruments camera" in res.stderr


# ---- both Picam interfaces are offered as camera types ---------------------------------------------------

class Stub:
    """Camera stub for the menu tests: records that it was created, has the cameras.py attributes."""
    created = []

    def __init__(self):
        Stub.created.append(type(self).__name__)
        self.name = "PICAM stub"
        self.Shutters, self.Modes, self.Gains = {"Full Frame": 0}, {"Low Noise": 0}, {"Low": 0}
        self.calls = []

    def getExptime(self): return 12.5
    def getMode(self): return "Low Noise"
    def getImage(self): return np.ones((2, 2))
    def setShutter(self, v): self.calls.append(("shutter", v))
    def setMode(self, v): self.calls.append(("mode", v))
    def setGain(self, v): self.calls.append(("gain", v))


class CtypesStub(Stub):
    pass


class LabStub(Stub):
    pass


@pytest.fixture
def stubs(monkeypatch):
    Stub.created.clear()
    monkeypatch.setattr(picam_pylablib, "PiLabCam", LabStub)
    fake_ctypes_cam = types.ModuleType("picam.ctypes_cam")   # the real one needs the SDK at import time
    fake_ctypes_cam.PiCam = CtypesStub
    monkeypatch.setitem(sys.modules, "picam.ctypes_cam", fake_ctypes_cam)


def test_cameras_start_offers_both_picam_types(stubs):
    assert isinstance(cameras.Start("PI"), CtypesStub)
    assert isinstance(cameras.Start("PI-pylablib"), LabStub)


@pytest.mark.parametrize("choice, expected", [("5", CtypesStub), ("6", LabStub)])
def test_viewer_menu_offers_both_picam_types(stubs, monkeypatch, choice, expected):
    monkeypatch.setattr("builtins.input", lambda prompt="": choice)
    cam = mappings.Start()
    assert isinstance(cam, mappings.PiViewerCam) and isinstance(cam._cam, expected)


def test_viewer_menu_text_lists_both(monkeypatch):
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt="": prompts.append(prompt) or "99")
    with pytest.raises(Exception, match="Invalid input"):
        mappings.Start()
    assert "ctypes" in prompts[0] and "pylablib" in prompts[0]


def test_viewer_wrapper_translates_the_interface(stubs):
    cam = mappings.PiViewerCam(LabStub())
    assert cam.name == "PICAM stub"
    assert list(cam.ShutterMap) == ["Full Frame"] and list(cam.HdrMap) == ["Low Noise"]
    assert cam.getTint() == 12.5 and cam.getHdr() == "Low Noise"
    flag, img = cam.getImage()
    assert flag == 1 and img.shape == (2, 2)
    cam.setHdr("Full Frame")          # Viewer.py sends the shutter choice through setHdr too
    cam.setHdr("Low Noise")
    cam.setGain("Low")
    assert cam._cam.calls == [("shutter", "Full Frame"), ("mode", "Low Noise"), ("gain", "Low")]


def test_viewer_wrapper_ignores_unknown_values(stubs, capsys):
    cam = mappings.PiViewerCam(LabStub())
    cam.setHdr("nonsense")
    cam.setGain("nonsense")
    assert cam._cam.calls == [] and capsys.readouterr().out.count("[Warning]") == 2


def test_viewer_wrapper_passes_other_calls_through(stubs):
    cam = mappings.PiViewerCam(LabStub())
    assert cam.getExptime() == 12.5


# ---- contract with the real pylablib class ---------------------------------------------------------------

def test_every_pylablib_method_used_exists_on_picamcamera():
    """FakeCam only proves PiLabCam is consistent with itself; this checks the names against real pylablib."""
    pytest.importorskip("pylablib")
    import re
    from pylablib.devices.PrincetonInstruments import PicamCamera
    source = open(picam_pylablib.__file__).read()
    used = set(re.findall(r"self\.cam\.([a-z_]+)\(", source))
    assert {"get_attribute", "set_roi", "wait_for_frame", "read_newest_image"} <= used   # the regex found the calls
    missing = sorted(n for n in used if not hasattr(PicamCamera, n))
    assert not missing, f"PiLabCam calls pylablib methods that do not exist: {missing}"
