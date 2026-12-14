#!/usr/bin/env python3
"""Make LWJGL's linux-arm64 natives loadable on OHOS.

lwjgl-sdl binds SDL3 by function pointer, so it ships libSDL3.so itself and
needs no shim -- we supply our own OHOS build instead. lwjgl-openal likewise
binds libopenal.so directly, but that one is C++ and has to be cross-compiled
(see scripts/build_openal.py). What is left is liblwjgl.so and
liblwjgl_opengl.so: plain C, and only a DT_NEEDED rewrite away from working.

The matching symbol shims live in runtime/cpp/libjvm_anchor.c.
"""

import argparse
import sys
import zipfile
from pathlib import Path

from prep_jdk import Elf

ROOT = Path(__file__).resolve().parent.parent

# glibc's versioned libc name, and the dynamic loader it pulls in. OHOS has
# neither; libc.so supplies everything the loader would have.
NEEDED_MAP = {
    "libc.so.6": "libc.so",
    "libm.so.6": "libm.so",
    "libdl.so.2": "libc.so",
    "libpthread.so.0": "libc.so",
    "ld-linux-aarch64.so.1": "libc.so",
}

MEMBERS = {
    "liblwjgl.so": "linux/arm64/org/lwjgl/liblwjgl.so",
    "liblwjgl_opengl.so": "linux/arm64/org/lwjgl/opengl/liblwjgl_opengl.so",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jars", type=Path, default=ROOT / "downloads" / "m2",
                    help="directory holding lwjgl-*-natives-linux-arm64.jar")
    ap.add_argument("--out", type=Path, default=ROOT / "sdk" / "lwjgl-payload")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    found = 0
    for name, member in MEMBERS.items():
        src = None
        for candidate in sorted(args.jars.glob("*-natives-linux-arm64.jar")):
            with zipfile.ZipFile(candidate) as z:
                if member in z.namelist():
                    raw = args.out / (name + ".orig")
                    raw.write_bytes(z.read(member))
                    src = (candidate, raw)
                    break
        if src is None:
            sys.exit(f"!! {member} not found in any jar under {args.jars}")
        jar, raw = src

        elf = Elf(raw)
        before = [n for _, _, n in elf.needed()]
        changed = []
        for old in before:
            new = NEEDED_MAP.get(old)
            if new and elf.replace_needed(old, new):
                changed.append(f"{old}->{new}")
        after = [n for _, _, n in elf.needed()]
        unmapped = [n for n in after if n not in ("libc.so", "libm.so")]
        if unmapped:
            sys.exit(f"!! {name}: unmapped DT_NEEDED {unmapped}; extend NEEDED_MAP")

        dest = args.out / name
        elf.save(dest)
        raw.unlink()
        print(f"  {name:<22} {jar.name}")
        print(f"    NEEDED: {', '.join(after)}"
              + (f"   ({'; '.join(changed)})" if changed else "   (unchanged)"))
        found += 1

    print(f"== {found} LWJGL natives ready in {args.out}")
    print("== libSDL3.so comes from the SDL3 cross-build, libopenal.so from build_openal.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())