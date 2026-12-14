#!/usr/bin/env python3
"""Build everything from the lock, in the order the dependencies require.

    python scripts/build_all.py                 full unsigned HAP
    python scripts/build_all.py --verify-only   sync + game jar + jar checks
    python scripts/build_all.py --skip-deps     inputs already fetched

CI uses --verify-only on Linux for a fast signal, and the full path on Windows
for the HAP. Both run the same commands a developer runs locally.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
JAR = ROOT / "unciv" / "harmonyos" / "build" / "libs" / "Unciv-harmonyos.jar"
HAP_DIR = ROOT / "host" / "entry" / "build" / "default" / "outputs" / "default"
JDK = ROOT / "sdk" / "host-jdk21"


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def java_home() -> Path:
    exe = "java.exe" if os.name == "nt" else "java"
    homes = [JDK]
    if os.environ.get("JAVA_HOME"):
        homes.append(Path(os.environ["JAVA_HOME"]))
    for home in homes:
        if (home / "bin" / exe).is_file():
            return home
    fail("no JDK 21 found; run scripts/fetch_deps.py --jdk or set JAVA_HOME")


def run(cmd: list, cwd: Path = ROOT, env: dict | None = None) -> None:
    print(f"\n$ {' '.join(str(c) for c in cmd)}", flush=True)
    t0 = time.time()
    p = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env)
    if p.returncode:
        fail(f"command failed ({p.returncode})")
    print(f"  took {time.time() - t0:.1f}s", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verify-only", action="store_true",
                    help="sync and build the game jar; no SDK, natives or HAP")
    ap.add_argument("--skip-sync", action="store_true")
    ap.add_argument("--skip-deps", action="store_true", help="do not call fetch_deps")
    ap.add_argument("--skip-native", action="store_true")
    ap.add_argument("--skip-hap", action="store_true")
    ap.add_argument("--rebuild-jdk", action="store_true")
    ap.add_argument("--npm-install", action="store_true",
                    help="run npm install in host/ before hvigor")
    ap.add_argument("--clean", action="store_true", help="rebuild natives and payloads")
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    args = ap.parse_args(argv)

    env = dict(os.environ)
    env["JAVA_HOME"] = str(java_home())
    env.setdefault("PYTHONUTF8", "1")
    env["PATH"] = str(Path(env["JAVA_HOME"]) / "bin") + os.pathsep + env.get("PATH", "")

    if not args.skip_sync:
        run([sys.executable, ROOT / "scripts" / "sync_unciv.py"], env=env)

    if not args.verify_only:
        if not args.skip_deps:
            run([sys.executable, ROOT / "scripts" / "fetch_deps.py",
                 "--game", "--jdk", "--sdk"], env=env)
        run([sys.executable, ROOT / "scripts" / "fetch_sources.py"], env=env)

        if args.clean:
            for d in (BUILD / "native", BUILD / "openal", BUILD / "gdx-natives"):
                shutil.rmtree(d, ignore_errors=True)

        if not args.skip_native:
            run([sys.executable, ROOT / "scripts" / "build_native.py",
                 "-j", str(args.jobs)], env=env)

            payload = ROOT / "sdk" / "jdk21-payload" / "jdk" / "lib" / "modules"
            if args.rebuild_jdk or not payload.is_file():
                run([sys.executable, ROOT / "scripts" / "build_jdk_image.py"], env=env)
            else:
                print(f"\n  jdk payload           {payload.parent} (reuse)")

            run([sys.executable, ROOT / "scripts" / "prep_lwjgl.py"], env=env)
            run([sys.executable, ROOT / "scripts" / "build_openal.py",
                 "-j", str(args.jobs)], env=env)
            run([sys.executable, ROOT / "scripts" / "build_gdx_natives.py"], env=env)

    gradlew = ROOT / "unciv" / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if not gradlew.is_file():
        fail(f"{gradlew} is missing -- sync the unciv submodule")
    cmd = ([str(gradlew), ":harmonyos:dist", "-Pharmonyos",
            "--no-daemon", "--console=plain"])
    if os.name == "nt":
        cmd = ["cmd", "/c", *cmd]
    run(cmd, cwd=ROOT / "unciv", env=env)

    run([sys.executable, ROOT / "scripts" / "check_jar.py"], env=env)

    if args.verify_only or args.skip_hap:
        print(f"\n  jar                   {JAR}")
        return 0

    if args.npm_install:
        run(["npm", "install", "--no-audit", "--no-fund"], cwd=ROOT / "host", env=env)

    cmd = [sys.executable, ROOT / "scripts" / "build_hap.py"]
    if args.clean:
        cmd.append("--clean")
    run(cmd, env=env)

    haps = sorted(HAP_DIR.glob("*.hap"))
    if not haps:
        fail(f"build reported success but no .hap under {HAP_DIR}")
    print("\n  artifacts:")
    for hap in haps:
        print(f"    {hap}  ({hap.stat().st_size / (1024 * 1024):.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
