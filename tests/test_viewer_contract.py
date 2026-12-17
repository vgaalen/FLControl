"""
Does every camera offer what the viewers call on it?

The GUIs cannot be started in a headless test run, so this reads them instead: it parses ``AlignmentViewer.py`` /
``Viewer.py`` for every ``cam.<name>`` they use and checks that each camera class provides it. The needed names are
derived from the source, so a new viewer feature that a camera lacks shows up here.
"""
import ast
import py_compile
import sys
from pathlib import Path

import pytest

import cameras
import mappings
from conftest import REPO


def used_on_cam(path):
    """Every attribute the file reads from a variable called ``cam`` or ``self.cam``."""
    names = set()
    for node in ast.walk(ast.parse(Path(path).read_text())):
        if not isinstance(node, ast.Attribute):
            continue
        v = node.value
        if (isinstance(v, ast.Name) and v.id == "cam") or \
                (isinstance(v, ast.Attribute) and v.attr == "cam" and isinstance(v.value, ast.Name)
                 and v.value.id == "self"):
            names.add(node.attr)
    return names


def class_attributes(path, class_name):
    """Methods and class-level names of ``class_name`` in a source file, without importing it."""
    for node in ast.walk(ast.parse(Path(path).read_text())):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            names = {n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            for n in ast.walk(node):                       # self.x = ... inside any method
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and \
                        isinstance(n.value, ast.Name) and n.value.id == "self":
                    names.add(n.attr)
            return names
    raise LookupError(class_name)


ALIGNMENT_NEEDS = used_on_cam(REPO / "AlignmentViewer.py") - {"Gains"}   # Gains is read only for Picam cameras
VIEWER_NEEDS = used_on_cam(REPO / "Viewer.py")


@pytest.mark.parametrize("script", ["AlignmentViewer.py", "Viewer.py", "HTTPServer.py", "Capture.py", "Execute.py"])
def test_scripts_compile(script, tmp_path):
    py_compile.compile(str(REPO / script), cfile=str(tmp_path / "x.pyc"), doraise=True)


def test_alignment_viewer_needs_are_what_we_expect():
    # guard against the AST extraction silently finding nothing
    assert {"getImage", "Start", "Stop", "shutdown", "getExptime", "setMode", "width", "height"} <= ALIGNMENT_NEEDS
    assert {"getTint", "ShutterMap", "HdrMap", "setHdr"} <= VIEWER_NEEDS


# ----------------------------------------------------------------------- cameras.py interface (AlignmentViewer)
def _picam_lab():
    from picam.pylablib_cam import PiLabCam
    return sorted(set(dir(PiLabCam)) | class_attributes(REPO / "picam" / "pylablib_cam.py", "PiLabCam"))


SOURCES = {   # kind -> (file, class) where the class is defined; read statically, nothing is imported
    "demo": ("cameras.py", "DemoCam"),
    "template": ("cameras.py", "CamTemplate"),
    "qhy": ("qhy/__init__.py", "QhyCam"),
    "allied": ("allied/__init__.py", "AlliedCam"),
    "picam-ctypes": ("picam/ctypes_cam.py", "PiCam"),
    "picam-pylablib": ("picam/pylablib_cam.py", "PiLabCam"),
}
ALIGNMENT_KINDS = ["demo", "template", "qhy", "allied", "picam-ctypes", "picam-pylablib"]


@pytest.mark.parametrize("kind", ALIGNMENT_KINDS)
def test_camera_offers_what_alignment_viewer_calls(kind):
    path, cls = SOURCES[kind]
    missing = sorted(ALIGNMENT_NEEDS - class_attributes(REPO / path, cls))
    assert not missing, f"{cls} lacks {missing}"


@pytest.mark.parametrize("model", ["cblue", "cred1", "cred2"])
def test_fli_camera_offers_what_alignment_viewer_calls(fli, monkeypatch, model):
    module, _ = fli(model)
    monkeypatch.setattr("builtins.input", lambda *a: "0")
    cam = module.start_fli_cam()
    missing = sorted(n for n in ALIGNMENT_NEEDS if not hasattr(cam, n))
    assert not missing, f"{type(cam).__name__} lacks {missing}"


# ----------------------------------------------------------------------------------- mappings.py (Viewer.py)
LEGACY_DYNAMIC = {"getTint", "setTint", "getTemp", "setTemp", "getGain", "setGain", "getFps", "setFps"}  # cam_func
LEGACY = ["DemoCam", "CamTemplate", "QhyCam", "AlliedCam", "Cblue", "Cred"]


@pytest.mark.parametrize("cls", LEGACY)
def test_legacy_camera_offers_what_viewer_calls(cls):
    have = class_attributes(REPO / "mappings.py", cls)
    if cls in ("Cblue", "Cred"):
        have |= class_attributes(REPO / "mappings.py", "FliCamera") | LEGACY_DYNAMIC
    missing = sorted(VIEWER_NEEDS - have)
    assert not missing, f"{cls} lacks {missing}"


def test_picam_wrapper_provides_the_viewer_tables():
    cam = type("C", (), {"name": "x", "Shutters": {"a": 0}, "Modes": {"b": 1}, "Gains": {}})()
    wrapped = mappings.PiViewerCam(cam)
    assert wrapped.ShutterMap == {"a": 0} and wrapped.HdrMap == {"b": 1}


# ------------------------------------------------------------------------------- viewer source consistency
def test_alignment_viewer_defines_every_fitting_attribute():
    tree = ast.parse((REPO / "AlignmentViewer.py").read_text())
    stored = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
    assert "img_radius" in stored
