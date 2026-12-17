"""
Stand-ins for the vendor SDKs, so every camera class can run without its hardware or driver.

* ``make_fli_sdk``   - replaces ``first_light.FliSdk_V2`` (First Light Imaging C-Blue / C-Red cameras)
* ``FakeQhyDll``     - replaces the ``qhyccd.dll`` that ``qhy.QhyCam`` loads through ctypes
* ``make_vmbpy``     - replaces Allied Vision's ``vmbpy`` module
* ``make_qhyccd`` / ``make_dao`` - replace the third-party modules the legacy ``mappings`` classes import

The fakes record what the code under test asked of them (``.log`` / ``.calls``) so tests can check the
conversation with the "hardware", not only the return values.
"""
import ctypes
import itertools
import types

import numpy as np

CTX = "fli-context"


# --------------------------------------------------------------------------------------------------- First Light
class Recorder:
    """Namespace like ``FliSdk.FliCredTwo``: every attribute is a callable that logs its call.

    Getters (``Get*``) return ``(True, 0.0)`` and everything else returns ``True`` unless ``returns`` says
    otherwise (a value, or a callable that receives the call arguments).
    """

    def __init__(self, name, log, returns=None):
        self._name, self._log, self.returns = name, log, returns if returns is not None else {}

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)

        def call(*args, **kwargs):
            self._log.append((self._name, attr) + args)
            value = self.returns.get(attr, (True, 0.0) if attr.startswith("Get") else True)
            return value(*args, **kwargs) if callable(value) else value

        call.__name__ = attr
        return call


class CroppingData(dict):
    """What FliSdk.CroppingData() gives: item assignment when writing, attribute access when reading."""

    def __getattr__(self, attr):
        try:
            return self[attr]
        except KeyError:
            raise AttributeError(attr) from None


def make_fli_sdk(model="cred2", frame=None, cameras=("fake-cam-0",)):
    """A fake ``first_light.FliSdk_V2`` module. ``model`` is one of cblue, cred1, cred2, cred3, cred."""
    sdk = types.ModuleType("first_light.FliSdk_V2")
    sdk.log = []
    sdk.model = model
    sdk.frame = np.arange(6 * 8, dtype=np.uint16).reshape(6, 8) if frame is None else frame
    sdk.cropping = {"enabled": False, "roi": CroppingData(col1=0, col2=0, row1=0, row2=0)}
    sdk._keepalive = []
    sdk._filling = itertools.count(100)
    log = sdk.log

    def logged(name, value):
        def fn(*args, **kwargs):
            log.append(("FliSdk", name) + args)
            return value(*args, **kwargs) if callable(value) else value
        fn.__name__ = name
        return fn

    def raw_image(ctx, index):
        data = (ctypes.c_uint16 * sdk.frame.size).from_buffer_copy(np.ascontiguousarray(sdk.frame).tobytes())
        sdk._keepalive.append(data)
        return ctypes.addressof(data)

    def set_cropping(ctx, status, state):
        sdk.cropping["enabled"] = bool(status)
        sdk.cropping["roi"] = CroppingData(state)
        return True

    plain = {
        "Init": CTX,
        "DetectGrabbers": ["grabber-0"],
        "DetectCameras": list(cameras),
        "SetCamera": True,
        "Update": True,
        "Start": True,
        "Stop": True,
        "IsCblueOne": model == "cblue",
        "IsCredOne": model == "cred1",
        "IsCredTwo": model == "cred2",
        "IsCredThree": model == "cred3",
        "IsCred": model == "cred",
        "GetCurrentImageDimension": lambda ctx: (sdk.frame.shape[1], sdk.frame.shape[0]),
        "GetCroppingState": lambda ctx: (True, sdk.cropping["enabled"], sdk.cropping["roi"]),
        "SetCroppingState": set_cropping,
        "GetBufferFilling": lambda ctx: next(sdk._filling),
        "GetRawImage": raw_image,
    }
    for name, value in plain.items():
        setattr(sdk, name, logged(name, value))
    sdk.CroppingData = CroppingData
    for ns in ("FliSerialCamera", "FliCblueSfnc", "FliCblueOne", "FliCred", "FliCredOne", "FliCredTwo",
               "FliCredThree"):
        setattr(sdk, ns, Recorder(ns, log))
    return sdk


# --------------------------------------------------------------------------------------------------------- QHY
class _FakeFunction:
    """One exported DLL function: accepts ``argtypes``/``restype`` assignments, logs calls, delegates."""

    def __init__(self, dll, name, impl):
        self.dll, self.name, self.impl = dll, name, impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        self.dll.calls.append((self.name,) + args)
        return self.impl(*args) if self.impl else 0


class FakeQhyDll:
    """Behaves like ``qhyccd.dll`` as far as ``qhy.QhyCam`` uses it: scan, open, chip info, params, frames."""

    def __init__(self, chip=(60, 40), handle=0x1234, ids=(b"QHY-FAKE-0",), open_queue=()):
        self.chip, self.handle, self.ids = chip, handle, list(ids)
        self.calls, self.params, self.funcs = [], {}, {}
        self.resolution = (0, 0) + tuple(chip)  # x, y, w, h
        self.last_frame = None
        self.frame_value = 7
        self.open_queue = list(open_queue)      # handles OpenQHYCCD returns first (0 = "could not open"); then ``handle``
        self.fail_set = False     # make SetQHYCCDParam report an error

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name not in self.funcs:
            self.funcs[name] = _FakeFunction(self, name, getattr(self, "_" + name, None))
        return self.funcs[name]

    def called(self, name):
        return [c[1:] for c in self.calls if c[0] == name]

    # ---- behaviour
    def _ScanQHYCCD(self):
        return len(self.ids)

    def _GetQHYCCDId(self, index, buf):
        buf.value = self.ids[index]
        return 0

    def _OpenQHYCCD(self, buf):
        return self.open_queue.pop(0) if self.open_queue else self.handle

    def _GetQHYCCDChipInfo(self, handle, chip_w, chip_h, image_w, image_h, pixel_w, pixel_h, bits):
        chip_w._obj.value, chip_h._obj.value = 36.0, 24.0
        image_w._obj.value, image_h._obj.value = self.chip
        pixel_w._obj.value = pixel_h._obj.value = 6.0
        bits._obj.value = 16
        return 0

    def _SetQHYCCDParam(self, handle, control, value):
        self.params[control] = value
        return 1 if self.fail_set else 0

    def _GetQHYCCDParam(self, handle, control):
        return self.params.get(control, 0.0)

    def _SetQHYCCDResolution(self, handle, x, y, w, h):
        self.resolution = (x, y, w, h)
        return 0

    def _GetQHYCCDSingleFrame(self, handle, w, h, bpp, channels, data):
        _, _, width, height = self.resolution
        frame = np.full((height, width), self.frame_value, dtype=np.uint16)
        frame[0, 0] = 1234
        self.last_frame = frame
        raw = frame.tobytes()
        ctypes.memmove(data, raw, len(raw))
        w._obj.value, h._obj.value, bpp._obj.value, channels._obj.value = width, height, 16, 1
        return 0


# ----------------------------------------------------------------------------------------------- Allied (vmbpy)
class _Feature:
    def __init__(self, name, value):
        self.name, self.value, self.sets = name, value, []

    def get_name(self):
        return self.name

    def get(self):
        return self.value

    def set(self, value):
        self.sets.append(value)
        self.value = value


class _Command:
    def __init__(self):
        self.runs, self._polls = 0, 0

    def run(self):
        self.runs += 1

    def is_done(self):
        self._polls += 1
        return self._polls > 1


class _Stream:
    def __init__(self):
        self.GVSPAdjustPacketSize = _Command()


class _Frame:
    def __init__(self, data):
        self._data = data

    def get_buffer(self):
        return self._data


class FakeVmbCamera:
    """A vmbpy ``Camera`` with the features ``allied.AlliedCam`` looks for."""

    def __init__(self, width=8, height=6, exposure_us=10000.0, fps=20.0):
        self.Width, self.Height = _Feature("Width", width), _Feature("Height", height)
        self.features = [
            _Feature("DeviceTemperature", 31.5), _Feature("DeviceTemperatureSelector", "Sensor"),
            _Feature("SensorTemperatureTargetSetpoint", 25.0), _Feature("ExposureTime", exposure_us),
            _Feature("AcquisitionFrameRate", fps), _Feature("Gain", 3.0), _Feature("SensorGain", 1.0),
            _Feature("PixelFormat", "Mono12"),
        ]
        self.ExposureTime = self.feature("ExposureTime")      # vmbpy also exposes features as attributes
        self.frame = np.arange(width * height, dtype=np.uint16).reshape(height, width)
        self.stream = _Stream()
        self.timeouts, self.stopped, self.streaming, self.queued = [], 0, False, []

    def feature(self, name):
        return next(f for f in self.features if f.name == name)

    def get_all_features(self):
        return list(self.features)

    def get_streams(self):
        return [self.stream]

    def get_frame(self, timeout_ms=2000):
        self.timeouts.append(timeout_ms)
        return _Frame(self.frame.tobytes())

    def start_streaming(self, *a, **k):
        self.streaming = True

    def stop_streaming(self):
        self.streaming, self.stopped = False, self.stopped + 1

    def is_streaming(self):
        return self.streaming

    def queue_frame(self, frame=None):
        self.queued.append(frame)
        return frame

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_vmbpy(cameras=None):
    """A fake ``vmbpy`` module. ``VmbSystem.get_instance()`` lists ``cameras`` (one FakeVmbCamera by default)."""
    mod = types.ModuleType("vmbpy")
    cams = [FakeVmbCamera()] if cameras is None else cameras

    class Camera: ...
    class Frame: ...
    class Stream: ...
    class AllocationMode: ...

    class VmbSystem:
        entered = 0

        @classmethod
        def get_instance(cls):
            return cls()

        def get_all_cameras(self):
            return list(cams)

        def __enter__(self):
            VmbSystem.entered += 1
            return self

        def __exit__(self, *exc):
            return False

    mod.Camera, mod.Frame, mod.Stream, mod.AllocationMode, mod.VmbSystem = Camera, Frame, Stream, AllocationMode, VmbSystem
    mod.cameras = cams
    return mod


# --------------------------------------------------------------- modules the legacy mappings.py classes import
def make_qhyccd(width=8, height=6):
    """Fake of the third-party ``qhyccd`` package (``from qhyccd import qhyccd; qhyccd.qhyccd()``)."""
    pkg = types.ModuleType("qhyccd")
    inner = types.ModuleType("qhyccd.qhyccd")

    class qhyccd:
        def __init__(self):
            self.exposureMS = 50.0
            self.live, self.closed, self.exposures = False, False, []

        def BeginLive(self):
            self.live = True

        def StopLive(self):
            self.live = False

        def close(self):
            self.closed = True

        def SetExposure(self, ms):
            self.exposureMS = ms
            self.exposures.append(ms)

        def getImage(self):
            return np.ones((height, width), dtype=np.uint16)

    inner.qhyccd = qhyccd
    pkg.qhyccd = inner
    return pkg, inner


def make_dao():
    """Fake of the ``dao`` shared-memory package."""
    mod = types.ModuleType("dao")

    class shm:
        instances = []

        def __init__(self, path, initial):
            self.path, self.data = path, initial
            shm.instances.append(self)

        def get_data(self, check=False):
            return self.data

        def set_data(self, data):
            self.data = data
            return True

    mod.shm = shm
    return mod
