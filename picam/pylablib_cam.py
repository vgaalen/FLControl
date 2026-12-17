"""
Princeton Instruments camera through pylablib, with the same interface as the ctypes ``picam.PiCam``.

This is the second of the two Picam options: ``picam.PiCam`` talks to the PICam library directly through ctypes,
``PiLabCam`` uses pylablib's wrapper of it (see ``picam.compat`` for how pylablib is made to work on Linux).
Both follow the camera interface of ``cameras.py`` so the viewers can use either one.

Units follow the ctypes version: exposure time in milliseconds, temperature in degrees Celsius.
"""

import logging
import threading
from contextlib import contextmanager
from time import sleep

import numpy as np

log = logging.getLogger(__name__)

# pylablib attribute names (PICam parameter names)
ATTR_EXPOSURE = "Exposure Time"
ATTR_FPS = "Frame Rate Calculation"
ATTR_TEMP = "Sensor Temperature Reading"
ATTR_TEMP_STATUS = "Sensor Temperature Status"
ATTR_TEMP_SET = "Sensor Temperature Set Point"
ATTR_MODE = "ADC Quality"
ATTR_SHUTTER = "Readout Control Mode"
ATTR_GAIN = "ADC Analog Gain"


class PiLabCam:
    def __init__(self, serial_number=None, camera=None):
        """
        Connect to a camera. Without arguments the camera is looked up through pylablib: the only camera found is
        used, with several the user is asked which one. `serial_number` selects one directly.
        `camera` is an already opened pylablib ``PicamCamera`` (or a stand-in for it, used by the tests).
        """
        self.capture_status = False
        self._lock = threading.RLock()
        self._thread = None
        self._timeout = 2.0   # seconds to wait for a frame before checking whether we should stop

        self.cam = camera if camera is not None else self._open(serial_number)
        info = self.cam.get_device_info()
        self.name = f"PICAM (pylablib) - {info.model} - {info.serial_number}"
        self.interface = info.interface

        # Same layout as picam.PiCam: option name -> value. pylablib takes the names themselves.
        self.Modes = self._options(ATTR_MODE)
        self.Shutters = self._options(ATTR_SHUTTER)
        self.Gains = self._options(ATTR_GAIN)

        self.width, self.height = self.cam.get_data_dimensions()
        self.latest_frame = np.zeros((self.height, self.width))
        self.exptime = self.getExptime()

    # --- connection ----------------------------------------------------------------------------------------

    @staticmethod
    def _open(serial_number):
        from picam.compat import import_picam
        PI = import_picam()
        cams = PI.list_cameras()
        if not cams:
            raise ConnectionError("No Princeton Instruments camera found through pylablib")
        if serial_number is None:
            if len(cams) == 1:
                serial_number = cams[0].serial_number
            else:
                for i, c in enumerate(cams):
                    print(f"{i}: {c.model} ({c.serial_number}, {c.interface})")
                serial_number = cams[int(input("Select camera #: "))].serial_number
        return PI.PicamCamera(serial_number)

    def _options(self, attribute):
        return {str(v): v for v in self.cam.get_attribute(attribute).values}

    # --- acquisition ---------------------------------------------------------------------------------------

    def Start(self):
        with self._lock:
            self._start()

    def Stop(self):
        with self._lock:
            self._stop()

    def _start(self):
        if self.capture_status:
            return
        self.cam.setup_acquisition(mode="sequence", nframes=4)
        self.cam.start_acquisition()
        self.capture_status = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _stop(self):
        self.capture_status = False
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=self._timeout + float(self.exptime) / 1000 + 1)
        self._thread = None
        if self.cam.acquisition_in_progress():
            self.cam.stop_acquisition()

    def _loop(self):
        while self.capture_status:
            try:
                self.cam.wait_for_frame(timeout=self._timeout + float(self.exptime) / 1000)
                img = self.cam.read_newest_image()
            except Exception as err:   # timeouts while waiting are normal with long exposures
                if self.capture_status:
                    log.info("Waiting for frame: %s", err)
                    sleep(0.05)
                continue
            if img is not None:
                self.latest_frame = np.asarray(img)

    @contextmanager
    def _paused(self):
        """Stop acquisition while settings change (PICam needs this), then resume if it was running."""
        with self._lock:
            was_running = self.capture_status
            self._stop()
            try:
                yield
            finally:
                if was_running:
                    self._start()

    def shutdown(self):
        with self._lock:
            self._stop()
            if self.cam.is_opened():
                self.cam.close()

    def getImage(self):
        return self.latest_frame

    def getImages(self, N):
        """Return N consecutive frames. Starts the acquisition if needed and restores the previous state."""
        was_running = self.capture_status
        if not was_running:
            self.Start()
        frames = []
        last = None
        while len(frames) < N:
            frame = self.latest_frame
            if frame is not last:
                frames.append(frame.copy())
                last = frame
            else:
                sleep(0.01)
        if not was_running:
            self.Stop()
        return np.array(frames)

    # --- getters -------------------------------------------------------------------------------------------

    def _get(self, attribute):
        return self.cam.get_attribute_value(attribute)

    def getFps(self):
        return self._get(ATTR_FPS)

    def getExptime(self):
        self.exptime = self._get(ATTR_EXPOSURE)
        return self.exptime

    def getGain(self):
        return self._get(ATTR_GAIN)

    def getTemp(self):
        return f"{self._get(ATTR_TEMP)}, {self._get(ATTR_TEMP_STATUS)}"

    def getTempSetpoint(self):
        return self._get(ATTR_TEMP_SET)

    def getRoi(self):
        """``"x,y,width,height,xbin,ybin"`` (the format setRoi takes)."""
        hstart, hend, vstart, vend, hbin, vbin = self.cam.get_roi()
        return f"{hstart},{vstart},{hend - hstart},{vend - vstart},{hbin},{vbin}"

    def getShutter(self):
        return self._get(ATTR_SHUTTER)

    def getMode(self):
        return self._get(ATTR_MODE)

    def getHdr(self):
        pass

    # --- setters -------------------------------------------------------------------------------------------

    def _set_option(self, attribute, options, choice):
        if choice not in options:
            raise ValueError(f"{choice!r} is not valid for {attribute}. Options are {list(options)}")
        with self._paused():
            self.cam.set_attribute_value(attribute, options[choice])

    def setFps(self, fps):
        print("Framerate is not settable")

    def setExptime(self, exptime):
        with self._paused():
            self.cam.set_attribute_value(ATTR_EXPOSURE, float(exptime))
        self.exptime = self.getExptime()

    def setGain(self, gain):
        self._set_option(ATTR_GAIN, self.Gains, gain)

    def setTemp(self, temp):
        with self._paused():
            self.cam.set_attribute_value(ATTR_TEMP_SET, float(temp))

    def setRoi(self, roi):
        """`roi` is ``"x,y,width,height,xbin,ybin"``."""
        x, y, w, h, xbin, ybin = [int(v) for v in str(roi).split(",")]
        with self._paused():
            self.cam.set_roi(x, x + w, y, y + h, xbin, ybin)
            self.width, self.height = self.cam.get_data_dimensions()

    def setHdr(self, hdr_mode):
        pass

    def setShutter(self, shutter):
        self._set_option(ATTR_SHUTTER, self.Shutters, shutter)

    def setMode(self, mode):
        self._set_option(ATTR_MODE, self.Modes, mode)
