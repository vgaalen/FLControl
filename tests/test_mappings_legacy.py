"""
The older camera interface in ``mappings.py`` (used by ``Viewer.py``): ``getTint``, ``getImage() -> [flag, img]``,
``ShutterMap`` / ``HdrMap``. Covers its decorator, the demo/template cameras, the QHY / Allied / Dao / FLI classes
and the start-up menu, all against fake vendor modules.
"""
import ctypes
import sys

import numpy as np
import pytest

import fakes
import mappings


# ------------------------------------------------------------------------------------------- @interface
def test_interface_returns_after_the_first_success():
    calls = []

    @mappings.interface
    def func():
        calls.append(1)
        return True, "value"

    assert func() == (True, "value")
    assert len(calls) == 1


def test_interface_retries_up_to_five_times_and_returns_the_last_result():
    results = iter([False, [False, 1], (False, 2), False, "last"])

    @mappings.interface
    def func():
        return next(results)

    assert func() == "last"


def test_interface_stops_retrying_once_it_succeeds():
    results = iter([False, [True, "ok"], "unused"])

    @mappings.interface
    def func():
        return next(results)

    assert func() == [True, "ok"]


def test_interface_turns_exceptions_into_a_negative_result(capsys):
    @mappings.interface
    def broken():
        raise RuntimeError("camera unplugged")

    assert broken() == (False, None)
    assert "broken returned negative result" in capsys.readouterr().out


# ------------------------------------------------------------------------------------- demo and template
def test_demo_camera_gives_black_frames_and_demo_readings():
    cam = mappings.DemoCam()
    assert cam.getImage().shape == (cam.height, cam.width) == (100, 100)
    assert not cam.getImage().any()
    for getter in ("getFps", "getTint", "getGain", "getTemp", "getRoi", "getShutter", "getHdr"):
        assert getattr(cam, getter)() == "DEMO"
    for setter in ("setFps", "setGain", "setTemp", "setRoi", "setHdr", "setShutter"):
        assert getattr(cam, setter)(1) is True
    assert cam.Start() is None and cam.Stop() is None and cam.shutdown() is None


def test_template_camera_implements_the_whole_viewer_interface():
    cam = mappings.CamTemplate()
    for name in ("Start", "Stop", "shutdown", "getImage", "getFps", "getTint", "getGain", "getTemp", "getRoi",
                 "getShutter", "getHdr", "setFps", "setGain", "setTemp", "setRoi", "setHdr", "setShutter"):
        assert callable(getattr(cam, name)), name
        getattr(cam, name)(*([1] if name.startswith("set") else []))
    assert cam.Shutters == {"N/A": 0} and cam.Modes == {"N/A": 0}


# --------------------------------------------------------------------------------------------------- QHY
@pytest.fixture
def old_qhy(fake_modules, monkeypatch):
    pkg, inner = fakes.make_qhyccd(width=8, height=6)
    fake_modules({"qhyccd": pkg, "qhyccd.qhyccd": inner})
    monkeypatch.setattr(mappings, "sleep", lambda s: None)
    return mappings.QhyCam()


def test_old_qhy_start_stop_toggle_live_mode(old_qhy):
    assert old_qhy.Start() is True and old_qhy.cam.live
    assert old_qhy.Stop() is True and not old_qhy.cam.live


def test_old_qhy_start_reports_failure_instead_of_raising(old_qhy, capsys):
    old_qhy.cam.BeginLive = lambda: 1 / 0
    assert old_qhy.Start() is False
    assert "Failed to start live mode" in capsys.readouterr().out


def test_old_qhy_readings_and_exposure(old_qhy):
    assert old_qhy.getImage().shape == (6, 8)
    assert old_qhy.getTint() == 50.0
    assert old_qhy.getFps() == pytest.approx(20.0)
    old_qhy.setFps(10)
    assert old_qhy.cam.exposures == [100.0]
    assert [old_qhy.getGain(), old_qhy.getTemp(), old_qhy.getRoi(), old_qhy.getShutter(), old_qhy.getHdr()] == ["?"] * 5


def test_old_qhy_unsupported_setters(old_qhy):
    assert [old_qhy.setGain(1), old_qhy.setTemp(1), old_qhy.setRoi("0"), old_qhy.setHdr("x"),
            old_qhy.setShutter("x")] == [False] * 5


def test_old_qhy_shutdown_closes_the_camera(old_qhy):
    old_qhy.shutdown()
    assert old_qhy.cam.closed and not old_qhy.cam.live


# ------------------------------------------------------------------------------------------------ Allied
@pytest.fixture
def old_allied(fake_modules):
    vmb = fakes.make_vmbpy()
    fake_modules({"vmbpy": vmb})
    return mappings.AlliedCam(), vmb.cameras[0]


def test_old_allied_uses_the_first_camera(old_allied):
    cam, vmb_cam = old_allied
    assert cam.cam is vmb_cam


def test_old_allied_streaming_controls(old_allied):
    cam, vmb_cam = old_allied
    cam.Start()
    assert vmb_cam.streaming
    cam.Stop()
    assert not vmb_cam.streaming
    assert cam.shutdown() is None


def test_old_allied_frames_come_from_the_stream_when_streaming(old_allied):
    cam, vmb_cam = old_allied
    cam.getImage()
    assert vmb_cam.timeouts                      # not streaming: single get_frame
    vmb_cam.streaming = True
    cam.getImage()
    assert len(vmb_cam.queued) == 1              # streaming: queue_frame


def test_old_allied_exposure_goes_through_the_feature(old_allied):
    cam, vmb_cam = old_allied
    assert cam.getTint() == 10000.0
    cam.setTint(2500.0)
    assert vmb_cam.feature("ExposureTime").sets == [2500.0]


def test_old_allied_other_settings_are_placeholders(old_allied):
    cam, _ = old_allied
    for getter in ("getFps", "getGain", "getTemp", "getRoi", "getShutter", "getHdr"):
        assert getattr(cam, getter)() is None
    for setter in ("setFps", "setGain", "setTemp", "setRoi", "setHdr", "setShutter"):
        assert getattr(cam, setter)(1) is None


# -------------------------------------------------------------------------------------------------- Dao
def test_dao_cam_can_be_created(fake_modules):
    fake_modules({"dao": fakes.make_dao()})
    mappings.DaoCam()


def test_dao_func_get_and_set_talk_to_the_shared_memory():
    shm = fakes.make_dao().shm("/tmp/x", np.zeros((1, 1)))
    func = mappings.dao_func.__new__(mappings.dao_func)
    func.shm = shm                                  # what __init__ is meant to do
    assert func.set(5.0) is True
    assert func.get() == 5.0


def test_dao_cam_start_stop_shutdown_are_not_implemented():
    cam = mappings.DaoCam.__new__(mappings.DaoCam)
    for method in (cam.start, cam.stop, cam.shutdown):
        with pytest.raises(NotImplementedError):
            method()


# ------------------------------------------------------------------------------------------------- FLI
def test_legacy_fli_camera_can_be_started(fli, monkeypatch):
    _, _ = fli("cred2")
    monkeypatch.setattr("builtins.input", lambda *a: "0")
    mappings.start_fli_cam()


@pytest.fixture
def old_fli(fli, monkeypatch):
    """Legacy FLI classes with the two missing module globals supplied, to test everything else in them."""
    def make(model="cred2", **kw):
        _, sdk = fli(model, **kw)
        monkeypatch.setattr(mappings, "FliSdk", sdk, raising=False)
        monkeypatch.setattr(mappings, "ctypes", ctypes, raising=False)
        monkeypatch.setattr("builtins.input", lambda *a: "0")
        return mappings.start_fli_cam(), sdk
    return make


@pytest.mark.parametrize("model, cls", [("cblue", "Cblue"), ("cred1", "Cred"), ("cred2", "Cred2"),
                                        ("cred3", "Cred"), ("cred", "Cred")])
def test_legacy_fli_model_selection(old_fli, model, cls):
    cam, _ = old_fli(model)
    assert type(cam).__name__ == cls


def test_legacy_fli_exposure_is_called_tint(old_fli):
    cam, sdk = old_fli("cred2")
    sdk.FliCredTwo.returns["GetTint"] = (True, 12.0)
    assert cam.getTint() == (True, 12.0)
    cam.setTint(4.0)
    assert ("FliCredTwo", "SetTint", fakes.CTX, 4.0) in sdk.log


def test_legacy_fli_roi_reports_full_frame(old_fli):
    cam, _ = old_fli("cred1", frame=np.zeros((10, 20), dtype=np.uint16))
    assert cam.getRoi() == (True, [0, 0, 0, 20, 10])


def test_legacy_fli_get_image_grabs_one_frame(old_fli):
    cam, sdk = old_fli("cred2")
    cam.getImage()
    assert len([c for c in sdk.log if c[1] == "GetRawImage"]) == 1


def test_legacy_fli_get_image_returns_the_frame(old_fli):
    cam, sdk = old_fli("cred2")
    np.testing.assert_array_equal(cam.getImage(), sdk.frame)


def test_legacy_fli_cred2_hdr_modes(old_fli):
    cam, sdk = old_fli("cred2")
    cam.setHdr("IMRO 5")
    assert ("FliCredTwo", "SetNbReadWoReset", fakes.CTX, 5) in sdk.log
    assert cam.getHdr()[0] is True


def test_legacy_cblue_shutter_and_pixel_format_names(old_fli):
    cam, sdk = old_fli("cblue")
    sdk.FliCblueSfnc.returns["GetSensorShutterMode"] = (True, 1)
    sdk.FliCblueSfnc.returns["GetPixelFormat"] = (True, 2)
    assert cam.getShutter() == (True, "Rolling")
    assert cam.getHdr() == "Mono12"
    cam.setShutter("Global")
    cam.setHdr("Mono10")
    assert ("FliCblueSfnc", "SetSensorShutterMode", fakes.CTX, 0) in sdk.log
    assert ("FliCblueSfnc", "SetPixelFormat", fakes.CTX, 1) in sdk.log


# ------------------------------------------------------------------------------------------------- menu
@pytest.mark.parametrize("choice, cls", [("1", "DemoCam")])
def test_menu_demo(monkeypatch, choice, cls):
    monkeypatch.setattr("builtins.input", lambda *a: choice)
    assert type(mappings.Start()).__name__ == cls


@pytest.mark.parametrize("choice, target", [("2", "start_fli_cam"), ("3", "QhyCam"), ("4", "AlliedCam")])
def test_menu_vendor_choices_build_the_matching_camera(monkeypatch, choice, target):
    sentinel = object()
    monkeypatch.setattr("builtins.input", lambda *a: choice)
    monkeypatch.setattr(mappings, target, lambda *a, **k: sentinel)
    assert mappings.Start() is sentinel


def test_menu_rejects_unknown_choice(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: "9")
    with pytest.raises(Exception, match="Invalid"):
        mappings.Start()


# ------------------------------------------------------------- more of the legacy FLI classes (globals supplied)
def test_legacy_cblue_start_and_bias(old_fli):
    cam, sdk = old_fli("cblue")
    sdk.FliCblueOne.returns["GetExposureTimeMinReg"] = (True, 0.02)
    cam.start()
    assert ("FliCblueOne", "SetDeviceCoolingEnable", fakes.CTX, True) in sdk.log
    assert cam.bias() is True
    assert ("FliCblueSfnc", "SetExposureTime", fakes.CTX, 0.02) in sdk.log


def test_legacy_cblue_roi_uses_the_sparse_registers(old_fli):
    cam, sdk = old_fli("cblue")
    assert cam.setRoi(1, 4, 2, 16, 8) is True
    sent = {c[1]: c[-1] for c in sdk.log if c[0] == "FliCblueOne" and c[1].startswith("SetSparse")}
    assert (sent["SetSparseWidth"], sent["SetSparseHeight"], sent["SetSparseOffsetX"]) == (16, 8, 4)


def test_legacy_cred_start_shutdown_and_bias(old_fli):
    cam, sdk = old_fli("cred1")
    sdk.FliCredOne.returns["GetMaxFpsUsb"] = (True, 500.0)
    sdk.FliCredOne.returns["GetTintRange"] = (True, 0.1, 9.0)
    cam.start()
    assert ("FliCredOne", "EnableRawImages", fakes.CTX, True) in sdk.log
    assert cam.shutdown() is True
    assert cam.bias()                                                 # truthy: every step reported success


def test_legacy_cred_roi_rules(old_fli):
    cam, sdk = old_fli("cred1")
    assert cam.setRoi(1, 16, 0, 64, 64) == 0                         # not on a 32-pixel boundary
    cam.setRoi(1, 32, 32, 64, 64)
    assert any(c[1] == "SetCroppingState" for c in sdk.log)


def test_legacy_fli_get_images_returns_a_stack(old_fli):
    cam, sdk = old_fli("cred2")
    res = cam.getImages(2)
    assert res[0] is True and res[1].shape == (2, 6, 8)


def test_legacy_fli_start_stop(old_fli):
    cam, sdk = old_fli("cred2")
    cam.Start()
    cam.Stop()
    assert [c[1] for c in sdk.log if c[1] in ("Start", "Stop")] == ["Start", "Stop"]
