"""
First Light Imaging cameras (``first_light`` package: C-Blue, C-Red One / Two / Three) on a fake FLI SDK.

The real SDK is a vendor shared library; ``fakes.make_fli_sdk`` replaces it, so everything *around* the SDK is
exercised: camera detection and model selection, the retry wrapper ``cam_func``, frame decoding, ROI handling.
"""
import numpy as np
import pytest

import fakes

MODELS = {"cblue": "Cblue", "cred1": "Cred", "cred2": "Cred2", "cred3": "Cred", "cred": "Cred"}


def calls(sdk, namespace=None, name=None):
    return [c for c in sdk.log if (namespace is None or c[0] == namespace) and (name is None or c[1] == name)]


@pytest.fixture
def start(fli, monkeypatch):
    """start("cred2") -> (camera, sdk): the camera as ``first_light.start_fli_cam`` builds it, picking index 0."""
    def _start(model="cred2", **kwargs):
        module, sdk = fli(model, **kwargs)
        monkeypatch.setattr("builtins.input", lambda *a: "0")
        return module.start_fli_cam(), sdk
    return _start


# ------------------------------------------------------------------------------------------- detection
@pytest.mark.parametrize("model, cls", MODELS.items())
def test_start_picks_the_class_matching_the_detected_model(start, model, cls):
    cam, sdk = start(model)
    assert type(cam).__name__ == cls
    assert cam.name == "fake-cam-0"
    assert calls(sdk, "FliSdk", "SetCamera")[0][2:] == (fakes.CTX, "fake-cam-0")
    assert calls(sdk, "FliSdk", "Update")            # SDK refreshed after choosing the camera


@pytest.mark.parametrize("model, namespace", [("cred1", "FliCredOne"), ("cred2", "FliCredTwo"),
                                              ("cred3", "FliCredThree"), ("cred", "FliCred")])
def test_cred_models_use_their_own_sdk_namespace(start, model, namespace):
    cam, sdk = start(model)
    cam.setExptime(2.5)
    assert calls(sdk, namespace, "SetTint"), f"{model} should talk to FliSdk.{namespace}"


def test_unknown_model_is_reported(start):
    with pytest.raises(NotImplementedError):
        start("none")


@pytest.mark.parametrize("cameras", [("Usb#",), ()])
def test_no_camera_found(start, cameras):
    # `Usb#` is the SDK's placeholder for "grabber present, no camera"; an empty list is "nothing at all"
    with pytest.raises((ConnectionError, IndexError)):
        start("cred2", cameras=cameras)


def test_camera_dimensions_come_from_the_sdk(start):
    cam, _ = start("cred2", frame=np.zeros((10, 20), dtype=np.uint16))
    assert (cam.width, cam.height) == (20, 10)


# ----------------------------------------------------------------------------------------------- frames
def test_get_image_returns_the_sdk_frame(start):
    frame = (np.arange(12 * 16) * 7 % 65535).astype(np.uint16).reshape(12, 16)
    cam, sdk = start("cred2", frame=frame)
    img = cam.getImage()
    assert img.shape == (12, 16) and img.dtype == np.uint16
    np.testing.assert_array_equal(img, frame)
    assert calls(sdk, "FliSdk", "GetRawImage")[0][-1] == -1          # -1 = newest frame


def test_get_images_collects_n_distinct_buffer_slots(start):
    cam, sdk = start("cred2")
    stack = cam.getImages(3)
    assert stack.shape == (3, 6, 8)
    np.testing.assert_array_equal(stack[2], sdk.frame)
    slots = [c[-1] for c in calls(sdk, "FliSdk", "GetRawImage")]
    assert slots == sorted(set(slots)) and len(slots) == 3         # every slot of the ring buffer read once


def test_get_images_waits_until_the_buffer_fills(start):
    cam, sdk = start("cred2")
    sdk._filling = iter([5, 5, 5, 6, 7, 8, 9, 10, 11])             # stays at 5 for two polls first
    cam.getImages(2)
    assert len(calls(sdk, "FliSdk", "GetBufferFilling")) >= 4


# ---------------------------------------------------------------------------------------------- start/stop
def test_start_runs_camera_setup_and_then_the_sdk(start):
    cam, sdk = start("cred2")
    cam.Start()
    order = [c[:2] for c in sdk.log if c[1] in ("EnableRawImages", "EnableBadPixel", "EnableLed", "Start")]
    assert order[-1] == ("FliSdk", "Start")
    assert ("FliCredTwo", "EnableRawImages") in order


def test_cblue_start_enables_cooling(start):
    cam, sdk = start("cblue")
    cam.Start()
    assert calls(sdk, "FliCblueOne", "SetDeviceCoolingEnable")[0][-1] is True


def test_stop_stops_the_sdk(start):
    cam, sdk = start("cred2")
    cam.Stop()
    assert calls(sdk, "FliSdk", "Stop")


def test_cred_shutdown_stops_streaming(start):
    cam, sdk = start("cred2")
    assert cam.shutdown() is True
    assert calls(sdk, "FliSdk", "Stop")


def test_cblue_shutdown_warms_up_first(start):
    cam, sdk = start("cblue")
    readings = iter([5.0, 10.0, 16.0])
    sdk.FliCblueSfnc.returns["GetDeviceTemperature"] = lambda ctx: (True, next(readings))
    assert cam.shutdown() is True
    assert calls(sdk, "FliCblueOne", "SetDeviceCoolingSetpoint")[0][-1] == 20


# ---------------------------------------------------------------------------------------------- settings
@pytest.mark.parametrize("model, namespace, getter, setter", [
    ("cred2", "FliCredTwo", "GetTint", "SetTint"),
    ("cblue", "FliCblueSfnc", "GetExposureTime", "SetExposureTime"),
])
def test_exposure_time_goes_through_the_models_sdk_calls(start, model, namespace, getter, setter):
    cam, sdk = start(model)
    getattr(sdk, namespace).returns[getter] = (True, 12.5)
    assert cam.getExptime() == (True, 12.5)
    cam.setExptime(3.0)
    assert calls(sdk, namespace, setter)[0][-1] == 3.0


@pytest.mark.parametrize("model", ["cred2", "cblue"])
def test_temperature_gain_fps_roundtrip_through_the_sdk(start, model):
    cam, sdk = start(model)
    for getter in ("getTemp", "getTempSetpoint", "getGain", "getFps"):
        assert getattr(cam, getter)()[0] is True
    for setter, value in (("setTemp", -10), ("setGain", 1), ("setFps", 30)):
        getattr(cam, setter)(value)
    assert any(c[-1] == -10 for c in sdk.log), "setTemp should reach the SDK"
    assert any(c[1] == "SetFps" and c[-1] == 30 for c in sdk.log)


def test_cam_func_retries_until_the_sdk_reports_success(start):
    cam, sdk = start("cred2")
    results = iter([False, (False, 0), (True, 42.0)])
    sdk.FliCredTwo.returns["GetTint"] = lambda ctx: next(results)
    assert cam.getExptime() == (True, 42.0)
    assert len(calls(sdk, "FliCredTwo", "GetTint")) == 3


def test_cam_func_converts_arguments_when_asked(fli):
    module, sdk = fli("cred2")
    cam = module.Cred2(fakes.CTX, sdk.FliCredTwo, "x")
    func = module.cam_func(cam, sdk.FliCredTwo.EnableBadPixel, convert=bool)
    func(1)
    assert calls(sdk, "FliCredTwo", "EnableBadPixel")[0][-1] is True


def test_cred_bad_pixel_correction_wrappers(start):
    cam, sdk = start("cred2")
    cam.setBadpx(True)
    cam.getBadpx()
    assert calls(sdk, "FliCredTwo", "EnableBadPixel") and calls(sdk, "FliCredTwo", "GetBadPixelState")


def test_cred_bias_goes_to_the_lowest_exposure_at_max_fps(start):
    cam, sdk = start("cred2")
    sdk.FliCredTwo.returns["GetMaxFpsUsb"] = (True, 600.0)
    sdk.FliCredTwo.returns["GetTintRange"] = (True, 0.05, 20.0)
    cam.bias()
    assert calls(sdk, "FliSerialCamera", "SetFps")[0][-1] == 600.0
    assert calls(sdk, "FliCredTwo", "SetTint")[0][-1] == 0.05


def test_cblue_bias_uses_minimum_exposure_register(start):
    cam, sdk = start("cblue")
    sdk.FliCblueOne.returns["GetExposureTimeMinReg"] = (True, 0.02)
    assert cam.bias() is True
    assert calls(sdk, "FliCblueSfnc", "SetExposureTime")[0][-1] == 0.02


def test_cblue_option_tables(start):
    cam, _ = start("cblue")
    assert cam.Shutters == {"Global": 0, "Rolling": 1, "GlobalReset": 2}
    assert cam.Modes == {"Mono8": 0, "Mono10": 1, "Mono12": 2}


def test_cred2_readout_modes_and_hdr_switching(start):
    cam, sdk = start("cred2")
    assert list(cam.Modes) == ["CDS", "HDR", "HDR Extended", "IMRO 2", "IMRO 5", "IMRO 10"]
    expected = {  # mode -> (hdr, hdr extended, reads without reset, raw images)
        "CDS": (False, False, 1, True), "HDR": (True, False, 1, False), "HDR Extended": (False, True, 1, False),
        "IMRO 2": (False, False, 2, False), "IMRO 5": (False, False, 5, False), "IMRO 10": (False, False, 10, False),
    }
    for mode, (hdr, ext, reads, raw) in expected.items():
        sdk.log.clear()
        cam.setHdr(mode)
        assert calls(sdk, "FliCredTwo", "EnableHdr")[0][-1] is hdr, mode
        assert calls(sdk, "FliCredTwo", "EnableHdrExtended")[0][-1] is ext, mode
        assert calls(sdk, "FliCredTwo", "SetNbReadWoReset")[0][-1] == reads, mode
        assert calls(sdk, "FliCredTwo", "EnableRawImages")[0][-1] is raw, mode


def test_cred2_unknown_hdr_mode_is_ignored(start):
    cam, sdk = start("cred2")
    cam.setHdr("nonsense")
    assert not calls(sdk, "FliCredTwo", "EnableHdr")


def test_cred2_get_hdr_reports_state_triplet(start):
    cam, sdk = start("cred2")
    sdk.FliCredTwo.returns.update(GetNbReadWoReset=5, GetHdrState=False, GetHdrExtendedState=True)
    assert cam.getHdr() == (True, [False, True, 5])


def test_cred2_raw_state(start):
    cam, sdk = start("cred2")
    sdk.FliCredTwo.returns["GetRawImagesState"] = True
    assert cam.getRaw() is True


# --------------------------------------------------------------------------------------------------- ROI
def test_roi_when_cropping_is_off_reports_the_full_frame(start):
    cam, _ = start("cred2", frame=np.zeros((10, 20), dtype=np.uint16))
    assert cam.getRoi() == [0, 0, 0, 20, 10]


def test_cblue_roi_uses_the_sparse_readout_registers(start):
    cam, sdk = start("cblue")
    assert cam.setRoi(1, 4, 2, 16, 8) is True
    sent = {c[1]: c[-1] for c in sdk.log if c[0] == "FliCblueOne" and c[1].startswith("SetSparse")}
    assert (sent["SetSparseWidth"], sent["SetSparseHeight"]) == (16, 8)
    assert (sent["SetSparseOffsetX"], sent["SetSparseOffsetY"]) == (4, 2)


def test_cred_roi_is_written_as_a_cropping_window(start):
    cam, sdk = start("cred1")
    cam.setRoi(1, 32, 64, 96, 32)
    roi = sdk.cropping["roi"]
    assert sdk.cropping["enabled"] is True
    assert (roi["col1"], roi["col2"], roi["row1"], roi["row2"]) == (32, 127, 64, 95)   # inclusive limits


def test_cred_rejects_roi_not_on_32_pixel_boundaries(start):
    cam, sdk = start("cred1")
    assert cam.setRoi(1, 16, 0, 64, 64) == 0
    assert not calls(sdk, "FliSdk", "SetCroppingState")


def test_cred_roi_refreshes_the_cached_dimensions(start):
    cam, sdk = start("cred1")
    sdk.frame = np.zeros((32, 96), dtype=np.uint16)        # what the SDK reports once cropping is on
    cam.setRoi(1, 0, 0, 96, 32)
    assert (cam.width, cam.height) == (96, 32)


def test_roi_with_cropping_on_reports_the_window(start):
    cam, sdk = start("cred1")
    sdk.cropping.update(enabled=True, roi=fakes.CroppingData(col1=32, col2=128, row1=64, row2=96))
    assert cam.getRoi() == [1, 32, 64, 97, 33]


def test_roi_roundtrip(start):
    cam, _ = start("cred1")
    cam.setRoi(1, 32, 64, 96, 32)
    assert cam.getRoi() == [1, 32, 64, 96, 32]


# --------------------------------------------------------------------------------------- known defects
@pytest.mark.parametrize("call", [lambda c: c.getShutter(), lambda c: c.setShutter("Global"),
                                  lambda c: c.getHdr(), lambda c: c.setHdr("Mono8")])
def test_cblue_shutter_and_hdr_accessors(start, call):
    cam, sdk = start("cblue")
    sdk.FliCblueSfnc.returns["GetSensorShutterMode"] = (True, 0)
    sdk.FliCblueSfnc.returns["GetPixelFormat"] = (True, 0)
    call(cam)


def test_cred_set_shutter_accepts_a_shutter_name(start):
    cam, _ = start("cred2")
    cam.setShutter("Not Supported")
