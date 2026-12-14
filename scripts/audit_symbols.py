#!/usr/bin/env python3
"""Report which symbols the JVM payload needs but the OHOS sysroot cannot supply.

Weak undefined symbols resolve to NULL and are harmless, so they are listed
separately from the strong ones. Every strong gap has to be defined by
runtime/cpp/libjvm_anchor.c, otherwise dlopen of the anchor fails outright.

Run this after prep_jdk.py and whenever the JDK or SDK version changes.
"""

import argparse
import struct
import sys
from pathlib import Path

SHT_DYNSYM = 11
SHT_STRTAB = 3


def read_elf(path: Path):
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    shoff = struct.unpack_from("<Q", data, 0x28)[0]
    shentsize = struct.unpack_from("<H", data, 0x3A)[0]
    shnum = struct.unpack_from("<H", data, 0x3C)[0]
    secs = []
    for i in range(shnum):
        o = shoff + i * shentsize
        vals = struct.unpack_from("<IIQQQQIIQQ", data, o)
        secs.append(dict(type=vals[1], offset=vals[4], size=vals[5], link=vals[6]))
    return data, secs


def symbols(path: Path):
    """Return {name: (binding, defined)} for the dynamic symbol table."""
    parsed = read_elf(path)
    if parsed is None:
        return {}
    data, secs = parsed
    out = {}
    for sec in secs:
        if sec["type"] != SHT_DYNSYM:
            continue
        strtab = secs[sec["link"]]
        if strtab["type"] != SHT_STRTAB:
            continue
        for off in range(sec["offset"], sec["offset"] + sec["size"], 24):
            name_off, info, other, shndx, value, size = struct.unpack_from(
                "<IBBHQQ", data, off)
            base = strtab["offset"] + name_off
            name = data[base:data.index(b"\0", base)].decode("utf-8", "replace")
            if not name:
                continue
            binding = info >> 4          # 0 LOCAL, 1 GLOBAL, 2 WEAK
            out[name] = (binding, shndx != 0)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--payload", required=True, type=Path,
                    help="payload root written by prep_jdk.py")
    ap.add_argument("--sysroot", required=True, type=Path,
                    help="OHOS sysroot lib dir, e.g. .../aarch64-linux-ohos")
    ap.add_argument("--anchor", type=Path,
                    help="built anchor .so; its exports count as supplied")
    ap.add_argument("--also", action="append", type=Path, default=[],
                    help="another shipped .so whose exports count as supplied")
    args = ap.parse_args()

    supplied = {}
    for lib in sorted(args.sysroot.glob("*.so")):
        for name, (binding, defined) in symbols(lib).items():
            if defined:
                supplied.setdefault(name, lib.name)
    for extra in ([args.anchor] if args.anchor else []) + args.also:
        if not extra.is_file():
            continue
        for name, (binding, defined) in symbols(extra).items():
            if defined:
                supplied.setdefault(name, extra.name)

    needed = {}
    for lib in sorted(args.payload.rglob("*.so")):
        for name, (binding, defined) in symbols(lib).items():
            if defined:
                # The whole payload is loaded RTLD_GLOBAL, so a JDK library
                # satisfies its siblings' references just as the sysroot does.
                supplied.setdefault(name, lib.name)
            else:
                needed.setdefault(name, [binding, []])[1].append(lib.name)

    strong, weak = [], []
    for name, (binding, users) in sorted(needed.items()):
        if name in supplied:
            continue
        (weak if binding == 2 else strong).append((name, users))

    print(f"== sysroot supplies {len(supplied)} symbols "
          f"from {len(list(args.sysroot.glob('*.so')))} libraries")
    print(f"== payload references {len(needed)} undefined symbols")

    print(f"\n-- WEAK gaps ({len(weak)}): resolve to NULL, no action needed")
    for name, _ in weak:
        print(f"   {name}")

    print(f"\n-- STRONG gaps ({len(strong)}): the anchor MUST define these")
    for name, users in strong:
        print(f"   {name:<24} needed by {', '.join(sorted(set(users))[:4])}")

    if strong:
        print("\n!! dlopen of the anchor will fail until these are defined")
        return 1
    print("\n== all strong symbols are covered")
    return 0


if __name__ == "__main__":
    sys.exit(main())