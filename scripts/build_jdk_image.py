#!/usr/bin/env python3
"""Build a minimal aarch64 OpenJDK 21 runtime and hand it to prep_jdk.py.

The shipped JDK used to be Alpine's full openjdk21-jre: 69 modules, a 142.6 MB
module image, 162.6 MB of payload. Unciv needs seven of those modules. jlink cuts
the image to ~26 MB and the payload to ~47 MB.

jlink runs on the host but builds for the target: pointing --module-path at the
aarch64 jmods is enough, no cross-toolchain involved. The jmods come from Alpine's
openjdk21-jmods APK, the same build as the JDK the payload was originally cut from.

Two things jlink does not do for us:
  * it leaves the native symbol tables in place (--strip-debug only touches Java
    debug attributes), so libjvm.so comes out at 23 MB instead of 18;
  * it produces musl-linked binaries, which prep_jdk.py then repoints at OHOS libc.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APK_NAME = "openjdk21-jmods-21.0.10_p7-r0.apk"
APK_URL = f"https://dl-cdn.alpinelinux.org/alpine/v3.21/community/aarch64/{APK_NAME}"

HOST_JDK = ROOT / "sdk" / "host-jdk21"
LLVM_STRIP = ROOT / "sdk" / "ohos" / "23" / "native" / "llvm" / "bin" / "llvm-strip.exe"

# The first six are what `jdeps --print-module-deps` reports for the game jar.
#
# jdk.charsets is the one jdeps cannot see. kotlin.text.Charsets is an object whose
# initialiser calls Charset.forName("ISO-8859-1"), and that class is touched by any
# use of Charsets.UTF_8 -- so without jdk.charsets the game dies with
# ExceptionInInitializerError before it draws anything. String lookups are invisible
# to bytecode analysis; javazoom's ID3 reader and gdx's FreeType bindings want it too.
#
# java.desktop stays because core/ uses java.awt.Rectangle for window bounds and
# Label.CENTER in UnitTable, and core/ is not ours to change. It is pure Java there:
# prep_jdk.py deliberately ships no AWT imaging natives.
MODULES = [
    "java.base", "java.desktop", "java.instrument", "java.management",
    "java.prefs", "jdk.unsupported", "jdk.charsets",
]


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def run(argv: list[str]) -> None:
    print("  $ " + " ".join(str(a) for a in argv), flush=True)
    subprocess.run([str(a) for a in argv], check=True)


def jdk_tool(name: str) -> Path:
    exe = name + (".exe" if os.name == "nt" else "")
    homes = [HOST_JDK]
    if os.environ.get("JAVA_HOME"):
        homes.append(Path(os.environ["JAVA_HOME"]))
    for home in homes:
        candidate = home / "bin" / exe
        if candidate.is_file():
            return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    fail(f"no {name} in sdk/host-jdk21, JAVA_HOME, or PATH")


def fetch_apk(dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {APK_NAME}")
    tmp = dest.with_suffix(".part")
    urllib.request.urlretrieve(APK_URL, tmp)
    tmp.rename(dest)
    return dest


def extract_jmods(apk: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(apk) as t:
        n = 0
        for m in t.getmembers():
            if m.name.endswith(".jmod"):
                (dest / Path(m.name).name).write_bytes(t.extractfile(m).read())
                n += 1
    if n == 0:
        fail(f"{apk} holds no .jmod files")
    print(f"  {n} jmods -> {dest}")
    return dest


def is_elf(p: Path) -> bool:
    with p.open("rb") as fh:
        return fh.read(4) == b"\x7fELF"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "sdk" / "jdk21-payload")
    ap.add_argument("--workdir", type=Path, default=ROOT / "build")
    ap.add_argument("--modules", default=",".join(MODULES))
    ap.add_argument("--keep-image", action="store_true",
                    help="leave the jlink output in place for inspection")
    args = ap.parse_args()

    jlink = jdk_tool("jlink")
    if not LLVM_STRIP.exists():
        fail(f"missing {LLVM_STRIP}")

    work = args.workdir
    work.mkdir(parents=True, exist_ok=True)
    apk = fetch_apk(ROOT / "downloads" / "jdk-musl" / APK_NAME)
    jmods = extract_jmods(apk, work / "jmods-aarch64")

    image = work / "jdk-aarch64-min"
    if image.exists():
        shutil.rmtree(image)
    run([jlink,
         "--module-path", jmods,
         "--add-modules", args.modules,
         "--strip-debug", "--no-header-files", "--no-man-pages",
         "--compress=zip-6",
         "--output", image])

    stripped = 0
    for p in sorted((image / "lib").rglob("*")):
        if p.is_file() and is_elf(p):
            before = p.stat().st_size
            run([LLVM_STRIP, "--strip-all", p])
            stripped += 1
            if before - p.stat().st_size > 1_000_000:
                print(f"    {p.name}: {before/1e6:.1f} -> {p.stat().st_size/1e6:.1f} MB")
    print(f"  stripped {stripped} native libraries")

    run([sys.executable, str(ROOT / "scripts" / "prep_jdk.py"),
         "--src", image, "--out", args.out, "--force"])

    if not args.keep_image:
        shutil.rmtree(image)


if __name__ == "__main__":
    main()