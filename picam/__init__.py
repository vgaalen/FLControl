"""
Princeton Instruments cameras (PICam).

Two interfaces to the same cameras, with the same camera interface (see cameras.py):
    picam.PiCam                      direct ctypes interface to the PICam library       (picam/ctypes_cam.py)
    picam.pylablib_cam.PiLabCam      through pylablib                                   (picam/pylablib_cam.py)
Finding the PICam runtime on Windows and Linux, and making pylablib use it, is in picam/compat.py.

PiCam is imported on first use: loading it needs the PICam SDK, which the pylablib camera does not.
"""


def __getattr__(name):
    if name == "PiCam":
        from picam.ctypes_cam import PiCam
        return PiCam
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
