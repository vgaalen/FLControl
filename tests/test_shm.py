"""``shm.py``: plain container for the shared-memory readings of the (legacy) camera servers."""
import shm


def test_shared_memory_starts_empty():
    s = shm.SharedMemory()
    for name in ("img", "bg", "dit", "fps", "gain", "temp", "temp_setpoint", "bl", "roi", "mode", "shutter"):
        assert getattr(s, name) is None, name


def test_shared_memory_fields_are_independent_per_instance():
    a, b = shm.SharedMemory(), shm.SharedMemory()
    a.gain = 3
    assert b.gain is None
