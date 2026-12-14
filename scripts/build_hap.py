#!/usr/bin/env python3
"""Build the HAP end to end: payload, ArkTS types, hvigor assembleHap.

Everything here was learned by getting the build to pass without DevEco Studio.
Three things the IDE would normally do for us are done explicitly:

  DEVECO_SDK_HOME  hvigor reads the SDK from this, not from local.properties.
                   The components must sit under an API-version directory
                   (sdk/ohos/23/{ets,js,native,previewer,toolchains}); a flat
                   layout is rejected as "SDK management mode has changed".

  java on PATH     PackageHap spawns `java` for the packing tool. The Windows
                   host JDK we already ship for building the game jar serves.

  oh_modules       The public SDK has no ohpm, so the two `file:` type packages
                   are staged by hand. A real ohpm install would do the same.

hvigor itself comes from repo.harmonyos.com/npm (see host/.npmrc); the public
Huawei cloud npm mirror does not carry @ohos/hvigor.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "host"
SDK = ROOT / "sdk" / "ohos"
HVIGOR = HOST / "node_modules" / "@ohos" / "hvigor" / "bin" / "hvigor.js"
TYPES = HOST / "entry" / "src" / "main" / "cpp" / "types"


def fail(msg):
    sys.exit(f"!! {msg}")


def java_bin() -> Path | None:
    exe = "java.exe" if os.name == "nt" else "java"
    homes = [ROOT / "sdk" / "host-jdk21"]
    if os.environ.get("JAVA_HOME"):
        homes.append(Path(os.environ["JAVA_HOME"]))
    for home in homes:
        candidate = home / "bin" / exe
        if candidate.is_file():
            return candidate.parent
    found = shutil.which("java")
    return Path(found).parent if found else None


def stage_type_packages():
    """Put the NAPI declarations where the ArkTS compiler resolves imports."""
    for lib in ("libmain", "libSDL3"):
        src = TYPES / lib
        if not src.is_dir():
            fail(f"{src} is missing -- the NAPI surface would compile as any")
        dst = HOST / "entry" / "oh_modules" / (lib + ".so")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
    print("  ArkTS NAPI types      libmain.so, libSDL3.so")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", default="debug", choices=["debug", "release"])
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--skip-payload", action="store_true",
                    help="reuse host/entry/libs/arm64-v8a as it stands")
    ap.add_argument("--sign", action="store_true",
                    help="then sign with the SDK's OpenHarmony key material (needs a device for the UDID)")
    args = ap.parse_args()

    if not HVIGOR.exists():
        fail(f"{HVIGOR} not installed -- run: npm install @ohos/hvigor @ohos/hvigor-ohos-plugin "
             f"in {HOST} (registry is set in host/.npmrc)")
    if not (SDK / "23" / "ets").is_dir():
        fail(f"{SDK / '23'} does not hold the SDK components")
    java = java_bin()
    if java is None:
        fail("no java for PackageHap -- expected sdk/host-jdk21 or JAVA_HOME")

    if not args.skip_payload:
        cmd = [sys.executable, str(ROOT / "scripts" / "package_hap.py")]
        if args.clean:
            cmd.append("--clean")
        subprocess.run(cmd, check=True)

    stage_type_packages()

    env = dict(os.environ)
    env["DEVECO_SDK_HOME"] = str(SDK)
    env["PATH"] = str(java) + os.pathsep + env.get("PATH", "")

    if args.clean:
        subprocess.run(["node", str(HVIGOR), "clean", "--no-daemon"], cwd=HOST, env=env, check=True)

    cmd = ["node", str(HVIGOR), "assembleHap", "-p", "product=default",
           "-p", f"buildMode={args.mode}", "--no-daemon"]
    r = subprocess.run(cmd, cwd=HOST, env=env)
    if r.returncode != 0:
        fail("hvigor assembleHap failed")

    out = HOST / "entry" / "build" / "default" / "outputs" / "default"
    haps = sorted(out.glob("*.hap"))
    if not haps:
        fail(f"build reported success but no .hap under {out}")
    for h in haps:
        print(f"\n  {h}  ({h.stat().st_size // (1024 * 1024)} MB)")

    if args.sign:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "sign_hap.py"),
                        "--hap", str(out / "entry-default-unsigned.hap")], check=True)


if __name__ == "__main__":
    main()