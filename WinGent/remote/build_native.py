"""Build WinGent/remote/wg_remote_native.dll from the C11 sources.

Compiles TailVision (analyzer + pacing/quality controller), MiniQr (QR encoder)
and TailOpus (CELT Opus encoder) with MinGW-w64 gcc into one shared library
loaded by WinGent/remote/native.py through ctypes.
"""
import glob
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "native_src")
OUT = os.path.join(HERE, "wg_remote_native.dll")

CANDIDATE_DIRS = [
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\mingw64\bin"),
    r"C:\msys64\ucrt64\bin",
    r"C:\mingw64\bin",
]


def find_gcc():
    exe = shutil.which("gcc")
    if exe:
        return exe
    for d in CANDIDATE_DIRS:
        cand = os.path.join(d, "gcc.exe")
        if os.path.isfile(cand):
            return cand
    raise SystemExit("gcc not found; install MinGW-w64 or add gcc to PATH")


def main():
    gcc = find_gcc()
    sources = []
    sources += sorted(glob.glob(os.path.join(SRC, "tailvision", "src", "*.c")))
    for name in ("MiniQr.c", "TailOpus.c"):
        p = os.path.join(SRC, "shared", name)
        if os.path.isfile(p):
            sources.append(p)
    if not sources:
        raise SystemExit("no C sources found under " + SRC)
    includes = [
        os.path.join(SRC, "tailvision", "include"),
        os.path.join(SRC, "tailvision", "src"),
        os.path.join(SRC, "shared"),
    ]
    cmd = [gcc, "-shared", "-O2", "-std=c11", "-DWINGENT_REMOTE_NATIVE",
           "-o", OUT] + ["-I" + p for p in includes] + sources
    print(" ".join(cmd))
    res = subprocess.run(cmd)
    if res.returncode != 0:
        raise SystemExit(res.returncode)
    print("Built", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
