#!/usr/bin/env python3
"""Cross-build OpenAL soft for OHOS, on top of the SDL3 we already built.

OpenAL soft has an SDL3 playback backend, and our SDL3 has the OHAudio driver,
so audio reaches the platform without writing a new OpenAL backend. Everything
else is turned off: the HAP has no ALSA, PulseAudio or Oboe to talk to.

LWJGL binds libopenal.so by function pointer, so the output must carry that
exact name -- no versioned SONAME.

Run scripts/build_native.py (or cmake --build build/native) first: this needs
build/native/SDL3/SDL3Config.cmake to exist.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from prep_jdk import Elf

ROOT = Path(__file__).resolve().parent.parent

OFF = [
    "ALSOFT_BACKEND_PIPEWIRE", "ALSOFT_BACKEND_PULSEAUDIO", "ALSOFT_BACKEND_ALSA",
    "ALSOFT_BACKEND_OSS", "ALSOFT_BACKEND_JACK", "ALSOFT_BACKEND_COREAUDIO",
    "ALSOFT_BACKEND_OBOE", "ALSOFT_BACKEND_OPENSL", "ALSOFT_BACKEND_PORTAUDIO",
    "ALSOFT_BACKEND_SDL2", "ALSOFT_BACKEND_WAVE", "ALSOFT_BACKEND_SOLARIS",
    "ALSOFT_BACKEND_SNDIO", "ALSOFT_BACKEND_WASAPI", "ALSOFT_BACKEND_DSOUND",
    "ALSOFT_BACKEND_WINMM",
    "ALSOFT_UTILS", "ALSOFT_EXAMPLES", "ALSOFT_TESTS", "ALSOFT_INSTALL",
    "ALSOFT_INSTALL_CONFIG", "ALSOFT_INSTALL_HRTF_DATA",
    "ALSOFT_INSTALL_AMBDEC_PRESETS", "ALSOFT_UPDATE_BUILD_VERSION",
    "ALSOFT_RTKIT", "ALSOFT_EAX",
]


def run(cmd, log, env=None):
    print("  " + " ".join(str(c) for c in cmd[:3]) + " ...", flush=True)
    with log.open("ab") as f:
        p = subprocess.run([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT,
                           env=env)
    if p.returncode:
        sys.exit(f"!! failed ({p.returncode}); see {log}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sdk", type=Path, default=ROOT / "sdk" / "ohos" / "23" / "native")
    ap.add_argument("--sdl-build", type=Path, default=ROOT / "build" / "native" / "SDL3")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "openal")
    ap.add_argument("--out", type=Path, default=ROOT / "sdk" / "lwjgl-payload")
    ap.add_argument("-j", type=int, default=8)
    args = ap.parse_args()

    src = ROOT / "third_party" / "openal-soft-1.24.3"
    if not (src / "CMakeLists.txt").is_file():
        sys.exit(f"!! OpenAL soft source not at {src}")
    if not (args.sdl_build / "SDL3Config.cmake").is_file():
        sys.exit(f"!! {args.sdl_build}/SDL3Config.cmake missing -- build SDL3 first")

    log = args.build.parent / "openal.log"
    args.build.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"")

    cmake = args.sdk / "build-tools" / "cmake" / "bin" / "cmake.exe"
    ninja = args.sdk / "build-tools" / "cmake" / "bin" / "ninja.exe"
    toolchain = args.sdk / "build" / "cmake" / "ohos.toolchain.cmake"
    for path in (cmake, ninja, toolchain):
        if not path.is_file():
            sys.exit(f"!! missing {path}")
    env = dict(os.environ)
    env["PATH"] = str(ninja.parent) + os.pathsep + env.get("PATH", "")

    cfg = [
        cmake, "-S", src.as_posix(), "-B", args.build.as_posix(), "-G", "Ninja",
        f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}",
        f"-DCMAKE_MAKE_PROGRAM={ninja.as_posix()}",
        "-DOHOS_ARCH=arm64-v8a",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_SKIP_BUILD_RPATH=ON",
        # LWJGL dlopens this file from lwjgl/ with RTLD_LOCAL, and the loader does
        # not resolve the bare "libSDL3.so" against the bundle lib root from there.
        # Naming that directory explicitly keeps one SDL3 in the process: a second
        # copy beside this one would mean a second event queue.
        "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,-rpath,/data/storage/el1/bundle/libs/arm64",
        f"-DSDL3_DIR={args.sdl_build.as_posix()}",
        "-DALSOFT_BACKEND_SDL3=ON", "-DALSOFT_REQUIRE_SDL3=ON",
        "-DALSOFT_CPUEXT_NEON=ON",
        "-DLIBTYPE=SHARED",
    ] + [f"-D{o}=OFF" for o in OFF]
    run(cfg, log, env)
    run([cmake, "--build", args.build.as_posix(), "--target", "OpenAL",
         "-j", str(args.j)], log, env)

    built = args.build / "libopenal.so"
    if not built.is_file():
        found = list(args.build.glob("libopenal*.so*"))
        sys.exit(f"!! no libopenal.so; found {found}")
    args.out.mkdir(parents=True, exist_ok=True)
    dest = args.out / "libopenal.so"
    elf = Elf(built)
    elf.replace_soname("libopenal.so")
    elf.save(dest)
    print(f"== {dest}  ({dest.stat().st_size:,} bytes)")

    # OpenAL is C++, so the HAP has to carry the NDK's libc++ runtime too.
    cxx = args.sdk / "llvm" / "lib" / "aarch64-linux-ohos" / "libc++_shared.so"
    if not cxx.is_file():
        sys.exit(f"!! {cxx} missing")
    (args.out / "libc++_shared.so").write_bytes(cxx.read_bytes())
    print(f"== {args.out / 'libc++_shared.so'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())