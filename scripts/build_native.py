#!/usr/bin/env python3
"""Cross-build the bootstrap layer and SDL3 with the SDK's own cmake/ninja.

This is the standalone half of runtime/cpp/CMakeLists.txt -- hvigor runs the same
CMake project during assembleHap, but OpenAL needs SDL3Config.cmake to exist
*before* the HAP build, so the tree has to be configurable on its own.

Outputs, all under build/native/:
  libmain.so          the bootstrap ArkTS loads
  libjvm.so           the anchor; its DT_NEEDED carries the device path of HotSpot
  SDL3/libSDL3.so     one mapping of SDL3 for the whole process
  SDL3/SDL3Config.cmake   what build_openal.py points -DSDL3_DIR at

Nothing here is installed into the HAP: package_hap.py leaves these three to
hvigor, which rebuilds them from the same sources.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd, log, env):
    print("  " + " ".join(str(c) for c in cmd[:3]) + " ...", flush=True)
    with log.open("ab") as f:
        f.write(("\n$ " + " ".join(str(c) for c in cmd) + "\n").encode())
        f.flush()
        p = subprocess.run([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT, env=env)
    if p.returncode:
        sys.exit(f"!! failed ({p.returncode}); see {log}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sdk", type=Path, default=ROOT / "sdk" / "ohos" / "23" / "native")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "native")
    ap.add_argument("--sdl-source", type=Path, default=ROOT / "third_party" / "SDL")
    ap.add_argument("--clean", action="store_true", help="throw away the CMake cache first")
    ap.add_argument("-j", type=int, default=8)
    args = ap.parse_args()

    toolchain = args.sdk / "build" / "cmake" / "ohos.toolchain.cmake"
    cmake = args.sdk / "build-tools" / "cmake" / "bin" / "cmake.exe"
    ninja = args.sdk / "build-tools" / "cmake" / "bin" / "ninja.exe"
    for path in (toolchain, cmake, ninja, args.sdl_source / "CMakeLists.txt"):
        if not path.exists():
            sys.exit(f"!! missing {path}")

    if args.clean and (args.build / "CMakeCache.txt").exists():
        (args.build / "CMakeCache.txt").unlink()

    args.build.mkdir(parents=True, exist_ok=True)
    log = args.build.parent / "native.log"
    log.write_bytes(b"")

    # The SDK ships both tools; putting them on PATH keeps cmake from picking up
    # a host ninja that does not understand the OHOS toolchain's response files.
    env = dict(os.environ)
    env["PATH"] = str(ninja.parent) + os.pathsep + env.get("PATH", "")

    # CMake parses backslashes in -D values as escapes, and SDL pastes SDL3_SOURCE_DIR
    # into a generated CMakeLists -- a Windows path there dies on "Invalid character
    # escape '\p'". Every path handed to cmake goes through as_posix().
    run([cmake.as_posix(), "-S", (ROOT / "runtime" / "cpp").as_posix(),
         "-B", args.build.as_posix(), "-G", "Ninja",
         f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}",
         f"-DCMAKE_MAKE_PROGRAM={ninja.as_posix()}",
         "-DOHOS_ARCH=arm64-v8a",
         "-DCMAKE_BUILD_TYPE=Release",
         f"-DSDL3_SOURCE_DIR={args.sdl_source.as_posix()}"], log, env)
    run([cmake.as_posix(), "--build", args.build.as_posix(), "-j", args.j], log, env)

    for name in ("libmain.so", "libjvm.so", "SDL3/libSDL3.so", "SDL3/SDL3Config.cmake"):
        produced = args.build / name
        if not produced.exists():
            sys.exit(f"!! build reported success but {produced} is missing")
        print(f"  {name:24} {produced.stat().st_size / 1e6:.1f} MB")
    print(f"\n  {args.build}")
    return 0


if __name__ == "__main__":
    sys.exit(main())