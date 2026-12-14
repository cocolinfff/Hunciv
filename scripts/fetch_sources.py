#!/usr/bin/env python3
"""Assemble third_party/SDL: upstream snapshot + the six modified files + our fixes.

The OpenHarmony video backend landed in SDL's main branch after the last formal
release, so the base is a commit rather than a release tarball. SDL_COMMIT below
is the tree this port is built against (self-reported 3.5.0). The tarball is
downloaded from that commit when missing; a fresh download of main will not be
the same tree, so do not substitute it.

Three layers, applied in order:
  1. upstream SDL main
  2. MindustryArkCore's six modified OpenHarmony files (the double-mapping bridge
     and the XComponent callback handover) -- GPL-2.0-only provenance, see
     NOTICE.md
  3. runtime/sdl-patches/*.patch -- three build fixes and one behaviour fix
     (per-event input logging off by default); each is described in its header
     and in NOTICE.md

Nothing here is a fork: the assembled tree stays outside version control so it
can be diffed against upstream at any time.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARBALL = ROOT / "downloads" / "sdl-main.tar.gz"
SDL_COMMIT = "212ad6b9785c0380e7fe66293a62772e9143a8af"
SDL_SENTINEL = "4f0b99c54ac8015c002fdcc21d9f96046e699152"  # CMakeLists.txt blob
UPSTREAM_URL = f"https://codeload.github.com/libsdl-org/SDL/tar.gz/{SDL_COMMIT}"
FRESH_MAIN_URL = "https://codeload.github.com/libsdl-org/SDL/tar.gz/refs/heads/main"
OVERLAY = ROOT / "third_party" / "MindustryArkCore" / "third_party" / "SDL" / "modified"
PATCHES = ROOT / "runtime" / "sdl-patches"
DEST = ROOT / "third_party" / "SDL"

# Where each published file belongs in the SDL tree.
OVERLAY_TARGETS = {
    "SDL_openharmony.c": "src/core/openharmony",
    "SDL_openharmonyevents.c": "src/video/openharmony",
    "SDL_openharmonyevents.h": "src/video/openharmony",
    "SDL_openharmonyvideo.c": "src/video/openharmony",
    "SDL_openharmonyvideo.h": "src/video/openharmony",
    "SDL_openharmonywindow.c": "src/video/openharmony",
}


def log(msg):
    print(msg, flush=True)


def fail(msg):
    sys.exit(f"!! {msg}")


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def verify_tarball():
    with tarfile.open(TARBALL, "r:gz") as t:
        for m in t:
            parts = m.name.split("/")
            if len(parts) == 2 and parts[1] == "CMakeLists.txt" and m.isfile():
                got = blob_sha(t.extractfile(m).read())
                if got != SDL_SENTINEL:
                    fail(f"{TARBALL} is not SDL {SDL_COMMIT}: CMakeLists.txt blob "
                         f"{got}. Delete it and rerun.")
                return
    fail(f"{TARBALL} has no root CMakeLists.txt")


def ensure_tarball(allow_fresh_main):
    if TARBALL.exists():
        log(f"  upstream snapshot     {TARBALL.name} ({TARBALL.stat().st_size // 1024} kB)")
    else:
        url = FRESH_MAIN_URL if allow_fresh_main else UPSTREAM_URL
        log(f"  fetching {url}")
        if allow_fresh_main:
            log("  !! fresh main, not the pinned commit; patches may not apply")
        TARBALL.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url) as r, TARBALL.open("wb") as f:
            shutil.copyfileobj(r, f)
    if not allow_fresh_main:
        verify_tarball()


def extract(dest):
    with tarfile.open(TARBALL, "r:gz") as t:
        roots = {m.name.split("/", 1)[0] for m in t.getmembers()}
        if len(roots) != 1:
            fail(f"expected a single top-level directory in the tarball, got {roots}")
        root = roots.pop()
        dest.parent.mkdir(parents=True, exist_ok=True)
        t.extractall(dest.parent, filter="data")
    (dest.parent / root).rename(dest)
    log(f"  upstream extracted    {dest}")


def apply_overlay(dest):
    for name, subdir in OVERLAY_TARGETS.items():
        src = OVERLAY / name
        if not src.exists():
            fail(f"{src} is missing -- MindustryArkCore must be checked out")
        target = dest / subdir / name
        if not target.parent.is_dir():
            fail(f"{target.parent} does not exist -- upstream layout changed")
        shutil.copyfile(src, target)
    log(f"  modified files        {len(OVERLAY_TARGETS)} overlaid")


def apply_patches(dest):
    patches = sorted(PATCHES.glob("*.patch"))
    if not patches:
        fail(f"no patches under {PATCHES}")
    for p in patches:
        r = subprocess.run(["git", "apply", "-p1", "--check", str(p)], cwd=dest)
        if r.returncode != 0:
            fail(f"{p.name} does not apply -- the base tree is not the expected one")
        subprocess.run(["git", "apply", "-p1", str(p)], cwd=dest, check=True)
        log(f"  patch                 {p.name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", type=Path, default=DEST)
    ap.add_argument("--force", action="store_true",
                    help="replace an existing assembled tree")
    ap.add_argument("--allow-fresh-main", action="store_true",
                    help="download main if the pinned snapshot is absent")
    args = ap.parse_args()

    dest = args.dest.resolve()
    if dest.exists():
        if not args.force:
            log(f"  {dest} already assembled -- pass --force to rebuild it")
            return
        shutil.rmtree(dest)

    log("assembling SDL3 for OpenHarmony")
    ensure_tarball(args.allow_fresh_main)
    extract(dest)
    apply_overlay(dest)
    apply_patches(dest)
    log(f"\n  {dest}")


if __name__ == "__main__":
    main()