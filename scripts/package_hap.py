#!/usr/bin/env python3
"""Assemble host/entry/libs/arm64-v8a/ -- everything hvigor will carry into the HAP.

The JDK image keeps its real file names. HotSpot stats <java.home>/lib/modules while
creating the VM, before -Djava.home is parsed, so the module image cannot be renamed
and cannot be assembled into the sandbox at runtime. hvigor's default collector only
takes "**/*.so*"; build-profile.json5 sets nativeLib.collectAllLibs to widen it to
"**/*". The game jar still wears a .so suffix -- nothing outside this project reads
that name, and the JVM opens a classpath entry by whatever name it is given.

The anchor (libjvm.so) and libSDL3.so must land at the top level of the HAP lib dir:
the anchor's baked-in DT_NEEDED is the absolute device path of the real HotSpot, and
that flat directory is the only place the loader resolves the bare name "libjvm.so"
that libjava.so declares. Two mappings of SDL3 would mean two event queues, so it
lives there and nowhere else; org.lwjgl.librarypath puts that directory first.
Both are built by hvigor from runtime/cpp/CMakeLists.txt, not assembled here.
"""

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ABI_DIR = ROOT / "host" / "entry" / "libs" / "arm64-v8a"


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def need(path: Path) -> Path:
    if not path.exists():
        fail(f"missing input: {path}")
    return path


def copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def copy_tree(src: Path, dst: Path) -> int:
    """Copy a prepared payload tree verbatim."""
    count = 0
    for item in sorted(src.rglob("*")):
        if item.is_dir():
            continue
        copy(item, dst / item.relative_to(src))
        count += 1
    return count


def build_helper_jar(game_jar: Path, out: Path) -> None:
    """NativeLoader alone, ahead of the game jar on the classpath.

    jvm.c calls it before any game class exists, so it must be reachable even if
    the game jar turns out to be unreadable. Keeping it separate also means the
    bootstrap does not depend on the fat jar's internal layout.
    """
    entries = [
        "com/unciv/app/harmonyos/NativeLoader.class",
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(game_jar) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        names = set(src.namelist())
        for entry in entries:
            if entry not in names:
                fail(f"{entry} is not in {game_jar.name} -- rebuild :harmonyos:dist")
            dst.writestr(entry, src.read(entry))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clean", action="store_true", help="wipe the output tree first")
    ap.add_argument("--gdx-natives", type=Path, default=ROOT / "build" / "gdx-natives",
                    help="directory holding libgdx.so and libgdx-freetype.so")
    args = ap.parse_args()

    if args.clean and ABI_DIR.exists():
        shutil.rmtree(ABI_DIR)
    ABI_DIR.mkdir(parents=True, exist_ok=True)

    # libmain.so, libjvm.so and libSDL3.so are NOT copied here: hvigor builds them
    # from runtime/cpp/CMakeLists.txt, and a second copy under libs/ makes
    # ProcessLibs fail on duplicates. This script only supplies what hvigor
    # does not build.
    payload = ROOT / "sdk" / "jdk21-payload"
    n = copy_tree(need(payload / "jdk"), ABI_DIR / "jdk")
    print(f"  JDK payload           {n} files")

    lwjgl = ROOT / "sdk" / "lwjgl-payload"
    for name in ["liblwjgl.so", "liblwjgl_opengl.so", "libc++_shared.so"]:
        copy(need(lwjgl / name), ABI_DIR / "lwjgl" / name)
    print("  LWJGL natives         3 files")

    # OpenAL belongs with the game natives: jvm.c preloads it from UNCIV_LIBS through
    # NativeLoader so the JVM registers it against the game's classloader.
    unciv_libs = ABI_DIR / "unciv"
    copy(need(lwjgl / "libopenal.so"), unciv_libs / "libopenal.so")
    for name in ["libgdx.so", "libgdx-freetype.so"]:
        src = args.gdx_natives / name
        if not src.exists():
            fail(f"{src} not built -- gdx's Pixmap and FreeType JNI live in it, "
                 f"the game cannot start without it")
        copy(src, unciv_libs / name)
    print("  Unciv natives         3 files")

    game_jar = need(ROOT / "unciv" / "harmonyos" / "build" / "libs" / "Unciv-harmonyos.jar")
    launcher = ABI_DIR / "launcher"
    copy(game_jar, launcher / "unciv.jar.so")
    build_helper_jar(game_jar, launcher / "helper.so")
    print(f"  game jar              {game_jar.stat().st_size / 1e6:.1f} MB (+ helper)")

    # The anchor's DT_NEEDED is baked at link time. If it disagrees with where the
    # real HotSpot actually lands, dlopen fails at runtime with nothing to fix it.
    anchor_target = (payload / "anchor-target.txt").read_text().strip()
    real = ABI_DIR / "jdk" / "lib" / "server" / "libjvm_real.so"
    if not real.exists():
        fail(f"the real HotSpot is not at {real}")
    print(f"  anchor pulls          {anchor_target}")

    total = sum(p.stat().st_size for p in ABI_DIR.rglob("*") if p.is_file())
    files = sum(1 for p in ABI_DIR.rglob("*") if p.is_file())
    print(f"\n  {ABI_DIR}\n  {files} files, {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main()