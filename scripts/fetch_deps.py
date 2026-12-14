#!/usr/bin/env python3
"""Fetch every external input the build needs, at the versions pinned here.

Nothing downloaded by this script is redistributed: the OpenHarmony SDK and
the host JDK land under sdk/ (gitignored), sources and archives under
downloads/. CI caches the extracted SDK and the finished payloads, not the
archives.

Groups:
  --game   SDL snapshot, OpenAL, libgdx + FreeType sources, LWJGL natives
  --jdk    host JDK 21 (skipped when JAVA_HOME already provides jlink)
  --sdk    OpenHarmony SDK 6.1.1 LTS, Windows or Linux components

With no group flag all three run. --check only reports what is missing.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS = ROOT / "downloads"

SDK_VERSION = "6.1.0.47"
SDK_TAR = DOWNLOADS / "ohos-sdk-6.1.1-LTS.tar.gz"
SDK_URL = ("https://repo.huaweicloud.com/openharmony/os/6.1.1-LTS/"
           "ohos-sdk-windows_linux-public.tar.gz")
SDK_SHA256 = "b55665d9e625966def3cc47cc9f09ab5e694d01c0fd9826b5b1b2a653d7d8d3c"
SDK_DIR = ROOT / "sdk" / "ohos" / "23"
SDK_COMPONENTS = ("ets", "js", "native", "previewer", "toolchains")

JDK_ZIP = DOWNLOADS / "temurin21-win-x64.zip"
JDK_URL = ("https://api.adoptium.net/v3/binary/version/"
           "jdk-21.0.13.1%2B2/windows/x64/jdk/hotspot/normal/eclipse")
JDK_SHA256 = "bbebea1469996b276683c9299c227b294f85c847039c82633218186a4ad4fbf2"
JDK_DIR = ROOT / "sdk" / "host-jdk21"

SDL_COMMIT = "212ad6b9785c0380e7fe66293a62772e9143a8af"
SDL_TAR = DOWNLOADS / "sdl-main.tar.gz"
SDL_URL = f"https://codeload.github.com/libsdl-org/SDL/tar.gz/{SDL_COMMIT}"
SDL_SENTINEL = "4f0b99c54ac8015c002fdcc21d9f96046e699152"  # CMakeLists.txt blob

OPENAL_TAR = DOWNLOADS / "openal-soft-1.24.3.tar.gz"
OPENAL_URL = "https://codeload.github.com/kcat/openal-soft/tar.gz/refs/tags/1.24.3"
OPENAL_DIR = ROOT / "third_party" / "openal-soft-1.24.3"

LIBGDX_TAR = DOWNLOADS / "libgdx-1.14.2.tar.gz"
LIBGDX_URL = "https://codeload.github.com/libgdx/libgdx/tar.gz/refs/tags/1.14.2"
LIBGDX_DIR = DOWNLOADS / "libgdx"

FREETYPE_COMMIT = "42608f77f20749dd6ddc9e0536788eaad70ea4b5"
FREETYPE_TAR = DOWNLOADS / "freetype-42608f77.tar.gz"
FREETYPE_URL = f"https://codeload.github.com/freetype/freetype/tar.gz/{FREETYPE_COMMIT}"
FREETYPE_DIR = LIBGDX_DIR / "extensions" / "gdx-freetype" / "jni" / "freetype"

# The Java sources carry the native method bodies that build_gdx_natives.py
# copies verbatim, so they have to come from the matching release jars.
GDX_SOURCES_JAR = "gdx-1.14.2-sources.jar"
GDX_SOURCES_URL = ("https://repo1.maven.org/maven2/com/badlogicgames/gdx/gdx/"
                   "1.14.2/gdx-1.14.2-sources.jar")
GDX_SOURCES_DIR = DOWNLOADS / "gdx-src"
GDX_SENTINEL = "com/badlogic/gdx/graphics/g2d/Gdx2DPixmap.java"

FT_SOURCES_JAR = "gdx-freetype-1.14.2-sources.jar"
FT_SOURCES_URL = ("https://repo1.maven.org/maven2/com/badlogicgames/gdx/"
                  "gdx-freetype/1.14.2/gdx-freetype-1.14.2-sources.jar")
FT_SOURCES_DIR = DOWNLOADS / "freetype-src"
FT_SENTINEL = "com/badlogic/gdx/graphics/g2d/freetype/FreeType.java"

LWJGL_JARS = (
    ("lwjgl-3.4.3-natives-linux-arm64.jar",
     "https://repo1.maven.org/maven2/org/lwjgl/lwjgl/3.4.3/lwjgl-3.4.3-natives-linux-arm64.jar"),
    ("lwjgl-opengl-3.4.3-natives-linux-arm64.jar",
     "https://repo1.maven.org/maven2/org/lwjgl/lwjgl-opengl/3.4.3/"
     "lwjgl-opengl-3.4.3-natives-linux-arm64.jar"),
)


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def download(url: str, dest: Path, want_sha: str | None = None) -> Path:
    if dest.exists():
        if want_sha and sha256(dest) != want_sha:
            fail(f"{dest} exists but its sha256 differs; delete it and retry")
        print(f"  cached                {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    print(f"  downloading           {dest.name}")
    try:
        with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            last = time.time()
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if time.time() - last >= 10:
                    pct = f" ({done * 100 // total}%)" if total else ""
                    print(f"    {done / 1e6:8.1f} MB{pct}", flush=True)
                    last = time.time()
    except Exception as e:
        tmp.unlink(missing_ok=True)
        fail(f"download failed: {url}\n  {e}")

    if want_sha and h.hexdigest() != want_sha:
        tmp.unlink(missing_ok=True)
        fail(f"{dest.name}: sha256 {h.hexdigest()} != pinned {want_sha}")
    tmp.replace(dest)
    print(f"  downloaded            {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def _safe_join(root: Path, name: str) -> Path:
    root = root.resolve()
    target = (root / name).resolve()
    if target != root and root not in target.parents:
        fail(f"archive escapes its destination: {name}")
    return target


def extract_tar(src: Path, dest: Path) -> None:
    """Extract a GitHub-style tarball, dropping its single top directory."""
    tmp = dest.parent / (dest.name + ".extract")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    print(f"  extracting            {src.name} -> {dest}")
    with tarfile.open(src, "r:*") as t:
        t.extractall(tmp, filter="data")
    roots = list(tmp.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        fail(f"{src.name}: expected one top-level directory, got {[r.name for r in roots]}")
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    roots[0].rename(dest)
    shutil.rmtree(tmp)


def extract_zip_component(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            target = _safe_join(dest, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as r, target.open("wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            mode = info.external_attr >> 16
            if mode & 0o111:
                target.chmod(0o755)


def sdk_ready() -> bool:
    return all((SDK_DIR / c / "oh-uni-package.json").is_file() for c in SDK_COMPONENTS)


def install_sdk(platform: str, force: bool, prune: bool) -> None:
    if sdk_ready() and not force:
        print(f"  sdk                   {SDK_DIR} ({SDK_VERSION})")
        return
    sdk_tar = download(SDK_URL, SDK_TAR, SDK_SHA256)

    zips = DOWNLOADS / "ohos-sdk-zips"
    if zips.exists():
        shutil.rmtree(zips)
    zips.mkdir(parents=True)
    print(f"  unpacking             {platform} components from {SDK_TAR.name}")
    seen_platform = False
    with tarfile.open(sdk_tar, "r:gz") as t:
        for m in t:
            name = m.name
            if name.startswith(f"ohos-sdk/{platform}/"):
                seen_platform = True
            elif seen_platform and name.startswith(("ohos-sdk/windows/", "ohos-sdk/linux/",
                                                   "ohos-sdk/ohos/")):
                break
            else:
                continue
            if not (m.isfile() and name.endswith(".zip")):
                continue
            out = zips / Path(name).name
            with t.extractfile(m) as r, out.open("wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            print(f"    {out.name} ({out.stat().st_size / 1e6:.1f} MB)")

    if force and SDK_DIR.exists():
        shutil.rmtree(SDK_DIR)
    SDK_DIR.mkdir(parents=True, exist_ok=True)
    for z in sorted(zips.glob("*.zip")):
        component = z.name.split("-", 1)[0]
        if component not in SDK_COMPONENTS:
            fail(f"unexpected SDK component archive {z.name}")
        dest = SDK_DIR / component
        if dest.exists():
            shutil.rmtree(dest)
        print(f"  installing            {component}")
        extract_zip_component(z, SDK_DIR)
    shutil.rmtree(zips)

    missing = [c for c in SDK_COMPONENTS
               if not (SDK_DIR / c / "oh-uni-package.json").is_file()]
    if missing:
        fail(f"SDK install is incomplete: {', '.join(missing)}")
    print(f"  sdk                   {SDK_DIR} ({SDK_VERSION})")
    if prune:
        sdk_tar.unlink(missing_ok=True)


def jlink_path(home: Path) -> Path:
    return home / "bin" / ("jlink.exe" if os.name == "nt" else "jlink")


def host_jdk_ready() -> Path | None:
    if jlink_path(JDK_DIR).is_file():
        return JDK_DIR
    env = os.environ.get("JAVA_HOME")
    if env and jlink_path(Path(env)).is_file():
        return Path(env)
    return None


def install_jdk(prune: bool) -> None:
    home = host_jdk_ready()
    if home:
        print(f"  host jdk              {home}")
        return
    if os.name != "nt":
        fail("no JDK with jlink found; set JAVA_HOME (the bundled zip is Windows-only)")
    zip_path = download(JDK_URL, JDK_ZIP, JDK_SHA256)
    print(f"  extracting            {zip_path.name} -> {JDK_DIR}")
    if JDK_DIR.exists():
        shutil.rmtree(JDK_DIR)
    JDK_DIR.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as z:
        roots = {n.split("/", 1)[0] for n in z.namelist()}
        if len(roots) != 1:
            fail(f"{zip_path.name}: expected one root directory, got {roots}")
        root = roots.pop()
        for info in z.infolist():
            rel = info.filename[len(root):].lstrip("/")
            if not rel:
                continue
            target = _safe_join(JDK_DIR, rel)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as r, target.open("wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
    if not jlink_path(JDK_DIR).is_file():
        fail(f"{JDK_DIR} has no jlink")
    print(f"  host jdk              {JDK_DIR}")
    if prune:
        zip_path.unlink(missing_ok=True)


def verify_sdl_tar(path: Path) -> None:
    with tarfile.open(path, "r:gz") as t:
        for m in t:
            parts = m.name.split("/")
            if len(parts) == 2 and parts[1] == "CMakeLists.txt" and m.isfile():
                got = blob_sha(t.extractfile(m).read())
                if got != SDL_SENTINEL:
                    fail(f"{path.name} is not the pinned SDL snapshot "
                         f"(CMakeLists.txt blob {got}); delete it and retry")
                return
    fail(f"{path.name} has no root CMakeLists.txt")


def has_java_source(root: Path, rel: str) -> bool:
    return any((root / sub / rel).is_file() for sub in ("", "gdx", "core"))


def extract_jar(jar: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    print(f"  extracting            {jar.name} -> {dest}")
    with zipfile.ZipFile(jar) as z:
        for info in z.infolist():
            target = _safe_join(dest, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as r, target.open("wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)


def install_java_sources() -> None:
    for dest, sentinel, jar_name, url in (
        (GDX_SOURCES_DIR, GDX_SENTINEL, GDX_SOURCES_JAR, GDX_SOURCES_URL),
        (FT_SOURCES_DIR, FT_SENTINEL, FT_SOURCES_JAR, FT_SOURCES_URL),
    ):
        if has_java_source(dest, sentinel):
            print(f"  java sources          {dest.name}")
            continue
        jar = download(url, DOWNLOADS / "m2" / jar_name)
        extract_jar(jar, dest)
        if not (dest / sentinel).is_file():
            fail(f"{jar_name}: {sentinel} is missing after extraction")


def install_game_sources(force: bool) -> None:
    sdl = download(SDL_URL, SDL_TAR)
    verify_sdl_tar(sdl)
    print(f"  sdl snapshot          {SDL_COMMIT[:12]}")

    if (OPENAL_DIR / "CMakeLists.txt").is_file() and not force:
        print(f"  openal                {OPENAL_DIR.name}")
    else:
        tar = download(OPENAL_URL, OPENAL_TAR)
        extract_tar(tar, OPENAL_DIR)

    if (LIBGDX_DIR / "gdx" / "jni" / "gdx2d" / "gdx2d.c").is_file() and not force:
        print(f"  libgdx                {LIBGDX_DIR.name}")
    else:
        tar = download(LIBGDX_URL, LIBGDX_TAR)
        extract_tar(tar, LIBGDX_DIR)

    if (FREETYPE_DIR / "include" / "freetype" / "freetype.h").is_file() and not force:
        print(f"  freetype              {FREETYPE_DIR.relative_to(ROOT)}")
    else:
        tar = download(FREETYPE_URL, FREETYPE_TAR)
        extract_tar(tar, FREETYPE_DIR)

    m2 = DOWNLOADS / "m2"
    m2.mkdir(parents=True, exist_ok=True)
    for name, url in LWJGL_JARS:
        if not (m2 / name).is_file():
            download(url, m2 / name)
    print(f"  lwjgl natives         {len(LWJGL_JARS)} jars")

    install_java_sources()


def check(groups: set[str]) -> int:
    missing: list[str] = []
    if "game" in groups:
        if not SDL_TAR.is_file():
            missing.append(str(SDL_TAR))
        if not (OPENAL_DIR / "CMakeLists.txt").is_file():
            missing.append(str(OPENAL_DIR))
        if not (LIBGDX_DIR / "gdx" / "jni" / "gdx2d" / "gdx2d.c").is_file():
            missing.append(str(LIBGDX_DIR))
        if not (FREETYPE_DIR / "include" / "freetype" / "freetype.h").is_file():
            missing.append(str(FREETYPE_DIR))
        if not has_java_source(GDX_SOURCES_DIR, GDX_SENTINEL):
            missing.append(str(GDX_SOURCES_DIR))
        if not has_java_source(FT_SOURCES_DIR, FT_SENTINEL):
            missing.append(str(FT_SOURCES_DIR))
        for name, _ in LWJGL_JARS:
            if not (DOWNLOADS / "m2" / name).is_file():
                missing.append(str(DOWNLOADS / "m2" / name))
    if "jdk" in groups and host_jdk_ready() is None:
        missing.append("host JDK with jlink (JAVA_HOME or sdk/host-jdk21)")
    if "sdk" in groups and not sdk_ready():
        missing.append(str(SDK_DIR))
    if missing:
        print("  missing:")
        for m in missing:
            print(f"    {m}")
        return 1
    print("  all requested inputs present")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", action="store_true", help="SDL/OpenAL/libgdx/freetype/LWJGL")
    ap.add_argument("--jdk", action="store_true", help="host JDK 21 with jlink")
    ap.add_argument("--sdk", action="store_true", help="OpenHarmony SDK")
    ap.add_argument("--check", action="store_true", help="report, download nothing")
    ap.add_argument("--platform", choices=("windows", "linux"), default=None,
                    help="SDK component set (default: host platform)")
    ap.add_argument("--force", action="store_true", help="re-extract source trees")
    ap.add_argument("--force-sdk", action="store_true", help="reinstall the SDK")
    ap.add_argument("--prune", action="store_true",
                    help="delete big archives after installing (CI)")
    args = ap.parse_args(argv)

    groups = {g for g in ("game", "jdk", "sdk") if getattr(args, g)}
    if not groups:
        groups = {"game", "jdk", "sdk"}

    if args.check:
        return check(groups)

    if "game" in groups:
        install_game_sources(args.force)
    if "jdk" in groups:
        install_jdk(args.prune)
    if "sdk" in groups:
        platform = args.platform or ("windows" if os.name == "nt" else "linux")
        install_sdk(platform, args.force_sdk, args.prune)
    return check(groups)


if __name__ == "__main__":
    sys.exit(main())
