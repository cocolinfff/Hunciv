#!/usr/bin/env python3
"""Check the built Unciv-harmonyos.jar before it is packed into a HAP.

Three failure modes are cheap to catch here and expensive on a device:
  * the manifest still names the desktop launcher, or the version drifted;
  * assets did not get merged into the fat jar;
  * the game now needs a JDK module the jlink image does not carry.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from build_jdk_image import MODULES
from unciv_lock import DEFAULT_LOCK, ROOT, LockError, load_lock

DEFAULT_JAR = ROOT / "unciv" / "harmonyos" / "build" / "libs" / "Unciv-harmonyos.jar"
MAIN_CLASS = "com.unciv.app.harmonyos.HarmonyLauncher"
NATIVE_LOADER = "com/unciv/app/harmonyos/NativeLoader.class"


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def find_tool(name: str) -> Path | None:
    exe = name + (".exe" if os.name == "nt" else "")
    homes = [ROOT / "sdk" / "host-jdk21"]
    if os.environ.get("JAVA_HOME"):
        homes.append(Path(os.environ["JAVA_HOME"]))
    for home in homes:
        candidate = home / "bin" / exe
        if candidate.is_file():
            return candidate
    found = shutil.which(name)
    return Path(found) if found else None


def manifest(z: zipfile.ZipFile) -> dict[str, str]:
    try:
        raw = z.read("META-INF/MANIFEST.MF").decode("utf-8", errors="replace")
    except KeyError:
        fail("the jar has no META-INF/MANIFEST.MF")
    lines: list[str] = []
    for line in raw.splitlines():
        if line.startswith(" ") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    out: dict[str, str] = {}
    for line in lines:
        if ": " in line:
            key, value = line.split(": ", 1)
            out[key.strip()] = value.strip()
    return out


def jdeps_modules(jar: Path) -> set[str]:
    tool = find_tool("jdeps")
    if tool is None:
        fail("no jdeps -- expected sdk/host-jdk21, JAVA_HOME, or PATH")
    p = subprocess.run([str(tool), "--print-module-deps", "--ignore-missing-deps",
                        "--multi-release", "21", str(jar)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        fail(f"jdeps failed:\n{p.stderr.strip()}")
    lines = [line.strip() for line in p.stdout.splitlines() if line.strip()]
    if not lines:
        fail("jdeps printed no module list")
    return {m.strip() for m in lines[-1].split(",") if m.strip()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jar", type=Path, default=DEFAULT_JAR)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    args = ap.parse_args(argv)

    jar = args.jar.resolve()
    if not jar.is_file():
        fail(f"{jar} is missing -- build :harmonyos:dist first")
    try:
        lock = load_lock(args.lock)
    except LockError as e:
        fail(str(e))

    with zipfile.ZipFile(jar) as z:
        names = set(z.namelist())
        info = manifest(z)

        if info.get("Main-Class") != MAIN_CLASS:
            fail(f"Main-Class is {info.get('Main-Class')!r}, expected {MAIN_CLASS!r}")
        version = info.get("Specification-Version")
        if version != lock.version:
            fail(f"Specification-Version is {version!r}, lock says {lock.version!r}")
        if NATIVE_LOADER not in names:
            fail(f"{NATIVE_LOADER} is missing from the fat jar")
        if not any(n.startswith("jsons/") and n.endswith(".json") for n in names):
            fail("jsons/ was not merged into the fat jar")
        if "Atlases.json" not in names:
            fail("Atlases.json is missing (assets were not merged)")
        shared = [n for n in names if n.endswith(".so")]
        if shared:
            fail("shared libraries leaked into the jar (exclude **/*.so): "
                 + ", ".join(sorted(shared)[:5]))

    modules = jdeps_modules(jar)
    missing = sorted(modules - set(MODULES))
    if missing:
        fail("the game needs JDK modules the jlink image does not contain: "
             + ", ".join(missing)
             + "\n     add them to MODULES in scripts/build_jdk_image.py and rebuild")

    print(f"  jar                   {jar.name} ({jar.stat().st_size / 1e6:.1f} MB)")
    print(f"  version               {version}")
    print(f"  modules               {', '.join(sorted(modules))}")
    print("  check                 ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
