"""``Capture.py`` (FITS writer) and ``Execute.py`` (monitoring loops, run plan)."""
import threading

import numpy as np
import pytest
from astropy.io import fits

import Capture
import Execute

pytestmark = pytest.mark.filterwarnings("ignore:Card is too long")   # astropy shortens long header comments


class RecordingCam:
    """Smallest camera ``capture`` accepts, with readings that are easy to recognise in a FITS header."""
    name = "Fake Cam"

    def __init__(self, frames=None, badpx=None):
        self.frames = np.arange(3 * 4 * 5, dtype=np.uint16).reshape(3, 4, 5) if frames is None else frames
        self.requested = []
        if badpx is not None:
            self.getBadpx = lambda: badpx

    def getExptime(self): return 12.5
    def getTemp(self): return -20.0
    def getTempSetpoint(self): return -25.0
    def getFps(self): return 30.0
    def getGain(self): return "High, 2"
    def getRoi(self): return [0, 0, 0, 5, 4]

    def getImages(self, n):
        self.requested.append(n)
        return self.frames[:n]


# ------------------------------------------------------------------------------------------------ capture
def test_capture_writes_frames_and_camera_settings_to_fits(tmp_path):
    cam = RecordingCam()
    out = tmp_path / "frames.fits"
    assert Capture.capture(cam, 2, file=str(out)) == 1
    assert cam.requested == [2]
    with fits.open(out) as hdul:
        np.testing.assert_array_equal(hdul[0].data, cam.frames[:2])
        h = hdul[0].header
        assert h["CAM_NAME"] == "Fake Cam"
        assert h["EXPTIME"] == "12.5" and h["FPS"] == "30.0" and h["GAIN"] == "High, 2"
        assert h["TEMP-DET"] == "-20.0" and h["TEMP-SET"] == "-25.0"
        assert h["TEMP-MIN"] == "-20.0" and h["TEMP-MAX"] == "-20.0"
        assert h["ROI"] == "[0, 0, 0, 5, 4]"
        assert "TIME-OBS" in h and "TIME-END" in h
        assert "BADPX_CR" not in h                       # this camera has no bad-pixel correction


def test_capture_appends_the_fits_extension(tmp_path):
    Capture.capture(RecordingCam(), 1, file=str(tmp_path / "noext"))
    assert (tmp_path / "noext.fits").exists()


def test_capture_overwrites_an_existing_file(tmp_path):
    out = tmp_path / "x.fits"
    Capture.capture(RecordingCam(), 1, file=str(out))
    Capture.capture(RecordingCam(), 3, file=str(out))
    with fits.open(out) as hdul:
        assert hdul[0].data.shape[0] == 3


def test_capture_records_bad_pixel_state_when_the_camera_has_it(tmp_path):
    out = tmp_path / "b.fits"
    Capture.capture(RecordingCam(badpx=(True, True)), 1, file=str(out))
    assert fits.getheader(out)["BADPX_CR"] == "(True, True)"


def test_capture_default_file_name_is_test_fits(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Capture.capture(RecordingCam(), 1)
    assert (tmp_path / "test.fits").exists()


def test_capture_with_the_demo_camera(tmp_path):
    import cameras
    cam = cameras.DemoCam()
    cam.name = "demo"
    cam.getImages = lambda n: np.stack([cam.getImage() for _ in range(n)])
    cam.getTempSetpoint = lambda: "DEMO"
    Capture.capture(cam, 2, file=str(tmp_path / "demo.fits"))
    header = fits.getheader(tmp_path / "demo.fits")
    assert header["TEMP-DET"] == "nan"                 # no numeric reading: recorded as nan, not a crash


def test_capture_temperature_with_fli_style_readings(tmp_path):
    cam = RecordingCam()
    cam.getTemp = lambda: (True, -20.0)
    out = tmp_path / "t.fits"
    Capture.capture(cam, 1, file=str(out))
    assert fits.getheader(out)["TEMP-DET"] == "-20.0"


# ------------------------------------------------------------------------------------------ monitoring
def test_execute_monitoring_writes_ten_frames_into_a_dated_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cam = RecordingCam(frames=np.zeros((10, 4, 5), dtype=np.uint16))
    Execute.execute_monitoring(cam)
    files = list((tmp_path / "data").glob("*/*.fits"))
    assert len(files) == 1
    assert fits.getdata(files[0]).shape == (10, 4, 5)
    assert files[0].parent.name.isdigit() and len(files[0].parent.name) == 8        # YYYYMMDD


def test_execute_monitoring_loop_captures_then_waits_ten_minutes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    waits = []

    def stop_after_first_wait(seconds):
        waits.append(seconds)
        raise KeyboardInterrupt            # the loop is `while True`: leave it the way a user would

    monkeypatch.setattr(Execute, "sleep", stop_after_first_wait)
    cam = RecordingCam(frames=np.zeros((10, 4, 5), dtype=np.uint16))
    with pytest.raises(KeyboardInterrupt):
        Execute.execute_monitoring_loop(cam)
    assert waits == [600]
    assert len(list((tmp_path / "data").glob("*/*.fits"))) == 1


# ------------------------------------------------------------------------------------- ContinuousCapture
def test_continuous_capture_loop_calls_the_capture_function(monkeypatch):
    got = []
    cc = Execute.ContinuousCapture(lambda *a: got.append(a), ("cam", 5, "file.fits"))
    cc.running = True
    monkeypatch.setattr(Execute, "sleep", lambda s: setattr(cc, "running", False))
    Execute.ContinuousCapture.loop(cc)               # the method itself (see the xfail test for the thread)
    assert got == [("cam", 5, "file.fits")]


def test_continuous_capture_stop_clears_the_running_flag():
    cc = Execute.ContinuousCapture(lambda *a: None, ())
    cc.running = True
    cc.stop_thread()
    assert cc.running is False


def test_continuous_capture_thread_captures(monkeypatch):
    got = []
    cc = Execute.ContinuousCapture(lambda *a: got.append(a), ("x",))
    monkeypatch.setattr(Execute, "sleep", lambda s: cc.stop_thread())
    cc.start_thread()
    cc.thread.join(timeout=5)
    cc.stop_thread()
    assert got


# ------------------------------------------------------------------------------------ ProgrammedCapture
def test_programmed_capture_can_be_created(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    plan = tmp_path / "plan.csv"
    plan.write_text("name,type,temp,gain,fps,exptime,num_frames,status,level\nbias1,bias,-20,1,10,1,5,False,0\n")
    Execute.ProgrammedCapture(RecordingCam(), file=str(plan))


# --------------------------------------------------- ProgrammedCapture._next_line (built without __init__)
def programmed(tmp_path, rows, cam=None, **attrs):
    """A ProgrammedCapture put together by hand, since its constructor cannot run (see above)."""
    import pandas as pd
    pc = Execute.ProgrammedCapture.__new__(Execute.ProgrammedCapture)
    pc.cam = cam or RecordingCam()
    pc.program = pd.DataFrame(rows)
    pc.file = str(tmp_path / "plan.csv")
    pc.n = len(pc.program)
    pc.itt, pc.status, pc.running = 0, None, True
    pc.out_dir = str(tmp_path)
    pc.events = []
    pc.progress_func = lambda **kw: pc.events.append(("progress", kw))
    pc.exit_status_func = lambda msg: pc.events.append(("exit", msg))
    for k, v in attrs.items():
        setattr(pc, k, v)
    return pc


ROW = dict(name="dark1", type="dark", temp=-20.0, gain=1, fps=10, exptime=5, num_frames=2, status=False, level=0)


def test_next_line_at_the_end_of_the_plan_reports_completion(tmp_path):
    pc = programmed(tmp_path, [ROW])
    pc.itt = 1
    assert pc._next_line() is True
    assert pc.running is False and ("exit", "Complete") in pc.events


def test_next_line_skips_finished_entries_and_moves_on(tmp_path):
    pc = programmed(tmp_path, [dict(ROW, status=True), ROW])
    pc._next_line()
    assert pc.itt == 1


def test_next_line_captures_a_dark_frame_set(tmp_path, monkeypatch):
    cam = RecordingCam()
    for name in ("setTemp", "setGain", "setFps", "setExptime"):
        setattr(cam, name, lambda v: None)
    monkeypatch.setattr("builtins.input", lambda *a: "")
    pc = programmed(tmp_path, [ROW], cam=cam)
    pc._next_line()
    assert (tmp_path / "dark1.fits").exists()
    assert pc.itt == 1 and pc.status == "covered"
    assert bool(pc.program.loc[0, "status"]) is True
    assert "True" in (tmp_path / "plan.csv").read_text()      # progress is saved to the plan file
