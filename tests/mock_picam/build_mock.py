"""Build the mock PICam shared library used by the camera-free tests (Linux/macOS with a C compiler)."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
IMPLEMENTED = re.compile(r"^(?:int|void)\s+(Picam\w+)\s*\(", re.M)


def pylablib_symbols():
    """Names of all library functions pylablib's Picam backend binds (parsed from its own source)."""
    import pylablib.devices.PrincetonInstruments.picam_defs as defs
    text = Path(defs.__file__).read_text()
    return sorted(set(re.findall(r'addfunc\(lib,\s*"(Picam\w+)"', text)))


def compiler():
    return shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


def build(outdir, name="libpicam.so.5.99.0"):
    """Compile the mock into `outdir` and return its path. Raises RuntimeError if impossible."""
    cc = compiler()
    if cc is None:
        raise RuntimeError("no C compiler (cc/gcc/clang) found")
    src = (HERE / "mock_picam.c").read_text()
    implemented = set(IMPLEMENTED.findall(src))
    symbols = pylablib_symbols()
    if not symbols:
        raise RuntimeError("could not read symbol list from pylablib")
    stubs = "".join(f"int {s}() {{ return 0; }}\n" for s in symbols if s not in implemented)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    c_file = outdir / "mock_picam_full.c"
    c_file.write_text(src + stubs)
    lib = outdir / name
    subprocess.run([cc, "-shared", "-fPIC", "-O0", "-o", str(lib), str(c_file)], check=True, capture_output=True)
    return lib


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "."))
