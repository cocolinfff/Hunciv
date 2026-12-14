#!/usr/bin/env python3
"""Assemble the HarmonyOS JVM payload from a musl-linked aarch64 OpenJDK 21.

Three jobs, in order:

1. Rewrite DT_NEEDED names the OHOS loader cannot resolve: Alpine's
   ``libc.musl-aarch64.so.1`` becomes the OHOS libc SONAME, and ``libz.so.1``
   becomes ``libz.so``. zlib's ``ZLIB_*`` symbol versions go with it -- OHOS
   exports the symbols unversioned, so the bindings are dropped rather than
   satisfied.
2. Clear the real HotSpot's SONAME and rename it to ``libjvm_real.so``. Every
   other JDK library declares a bare ``libjvm.so`` dependency, which must land
   on the anchor instead -- see runtime/cpp/libjvm_anchor.c.
3. Lay the tree out the way hvigor will carry it, under its real names. HotSpot
   derives java.home from libjvm's own location and stats ``<java.home>/lib/modules``
   during ``JNI_CreateJavaVM``, before any ``-D`` option is parsed -- so the module
   image cannot be renamed, and nothing can be assembled into the sandbox in time.
   ``buildOption.nativeLib.collectAllLibs`` makes hvigor collect ``**/*`` instead of
   its default ``**/*.so*``, which is what lets the plain names through.

The rewrite is in-place and only ever shortens a name, so no section has to
grow. Strings that a linker suffix-merged into the tail of the old name are
checked for before anything is written.
"""

import argparse
import shutil
import struct
import sys
from pathlib import Path

SHT_STRTAB = 3
SHT_DYNAMIC = 6
SHT_DYNSYM = 11
SHT_GNU_VERNEED = 0x6FFFFFFE
SHT_GNU_VERSYM = 0x6FFFFFFF
DT_NEEDED = 1
DT_STRTAB = 5
DT_SONAME = 14
DT_RPATH = 15
DT_RUNPATH = 29
DT_VERNEED = 0x6FFFFFFE
DT_VERNEEDNUM = 0x6FFFFFFF

MUSL_NEEDED = "libc.musl-aarch64.so.1"

# Alpine's zlib carries the Linux SONAME and a version script; OHOS ships plain
# libz.so with neither. Renaming alone would leave libzip asking for ZLIB_1.2.0.
ZLIB_NEEDED = "libz.so.1"
ZLIB_OHOS = "libz.so"

# musl spells the environment pointer four ways; they are all the same object.
# OHOS libc exports only `environ`, so the aliases are repointed at it rather
# than shimmed -- a shim would be a second pointer that setenv could desync.
ENVIRON_ALIASES = ["__environ", "_environ", "___environ"]

# HotSpot plus the class-library natives Unciv actually reaches.
#
# AWT imaging is deliberately absent: libfontmanager wants FreeType and
# libjavajpeg wants libjpeg.so.8, neither of which OHOS ships. Unciv renders
# text through gdx-freetype and images through gdx, so nothing asks for them.
# java.awt.Rectangle survives because it is pure Java -- no native behind it.
# libawt_xawt is out regardless: it wants X11.
JDK_LIBS = [
    "libjava.so", "libjimage.so", "libzip.so", "libnet.so", "libnio.so",
    "libverify.so", "libjsig.so", "libmanagement.so", "libmanagement_ext.so",
    "libawt.so", "libawt_headless.so", "libprefs.so", "libextnet.so",
    "libsctp.so", "libjaas.so",
]

# Everything under these directories is copied verbatim into the image.
CONF_DIRS = ["conf", "lib/security", "lib/jfr"]


class Elf:
    """Just enough ELF64 to find .dynamic and its string table."""

    def __init__(self, path: Path):
        self.path = path
        self.data = bytearray(path.read_bytes())
        if self.data[:4] != b"\x7fELF":
            raise ValueError(f"{path}: not ELF")
        if self.data[4] != 2:
            raise ValueError(f"{path}: not ELF64")
        self.shoff = struct.unpack_from("<Q", self.data, 0x28)[0]
        self.shentsize = struct.unpack_from("<H", self.data, 0x3A)[0]
        self.shnum = struct.unpack_from("<H", self.data, 0x3C)[0]
        self.sections = [self._section(i) for i in range(self.shnum)]
        self.dynamic = next((s for s in self.sections if s["type"] == SHT_DYNAMIC), None)

    def _section(self, i):
        off = self.shoff + i * self.shentsize
        name, typ, flags, addr, offset, size, link, info, align, entsize = struct.unpack_from(
            "<IIQQQQIIQQ", self.data, off)
        return dict(name=name, type=typ, flags=flags, addr=addr, offset=offset,
                    size=size, link=link, info=info, align=align, entsize=entsize,
                    hdr=off)

    def dynstr(self):
        if self.dynamic is None:
            return None
        return self.sections[self.dynamic["link"]]

    def dyn_entries(self):
        d = self.dynamic
        if d is None:
            return
        for off in range(d["offset"], d["offset"] + d["size"], 16):
            tag, val = struct.unpack_from("<QQ", self.data, off)
            if tag == 0:
                return
            yield off, tag, val

    def cstr(self, strtab, offset):
        base = strtab["offset"] + offset
        end = self.data.index(b"\0", base)
        return self.data[base:end].decode("utf-8", "replace")

    def needed(self):
        st = self.dynstr()
        if st is None:
            return []
        return [(off, val, self.cstr(st, val))
                for off, tag, val in self.dyn_entries() if tag == DT_NEEDED]

    def soname(self):
        st = self.dynstr()
        if st is None:
            return None
        for off, tag, val in self.dyn_entries():
            if tag == DT_SONAME:
                return off, val, self.cstr(st, val)
        return None

    def _string_offsets(self):
        """Every dynstr offset something points at, for the overlap check."""
        st = self.dynstr()
        used = set()
        for _, tag, val in self.dyn_entries():
            if tag in (DT_NEEDED, DT_SONAME, DT_RPATH, DT_RUNPATH):
                used.add(val)
        for sec in self.sections:
            # .dynsym names live in the same table; sh_link points at dynstr.
            if sec["type"] == 11 and sec["link"] == self.dynamic["link"]:
                for off in range(sec["offset"], sec["offset"] + sec["size"], 24):
                    used.add(struct.unpack_from("<I", self.data, off)[0])
        return st, used

    def replace_needed(self, old: str, new: str) -> bool:
        """Shorten a DT_NEEDED string in place. Returns True if it changed."""
        if len(new) > len(old):
            raise ValueError(f"{self.path}: '{new}' is longer than '{old}'")
        st = self.dynstr()
        if st is None:
            return False
        target = None
        for off, tag, val in self.dyn_entries():
            if tag == DT_NEEDED and self.cstr(st, val) == old:
                target = val
                break
        if target is None:
            return False

        _, used = self._string_offsets()
        span = range(target + 1, target + len(old) + 1)
        clash = [o for o in used if o in span and o != target]
        if clash:
            raise ValueError(
                f"{self.path}: suffix-merged strings at {clash} overlap '{old}'; "
                "refusing to corrupt them")

        base = st["offset"] + target
        self.data[base:base + len(new)] = new.encode()
        self.data[base + len(new)] = 0
        return True

    def clear_soname(self) -> bool:
        """Point DT_SONAME at dynstr[0], which is always the empty string."""
        found = self.soname()
        if found is None:
            return False
        off, _, _ = found
        struct.pack_into("<Q", self.data, off + 8, 0)
        return True

    def replace_soname(self, new: str) -> bool:
        """Shorten the DT_SONAME string in place. Returns True if it changed."""
        found = self.soname()
        if found is None:
            return False
        _, target, old = found
        if old == new:
            return False
        if len(new) > len(old):
            raise ValueError(f"{self.path}: '{new}' is longer than '{old}'")
        st = self.dynstr()
        _, used = self._string_offsets()
        clash = [o for o in used
                 if o in range(target + 1, target + len(old) + 1) and o != target]
        if clash:
            raise ValueError(
                f"{self.path}: suffix-merged strings at {clash} overlap '{old}'; "
                "refusing to corrupt them")
        base = st["offset"] + target
        self.data[base:base + len(new)] = new.encode()
        self.data[base + len(new)] = 0
        return True

    def _dynsym(self):
        return next((s for s in self.sections if s["type"] == SHT_DYNSYM), None)

    def _find_str_offset(self, strtab, want: str):
        """Offset of an existing NUL-terminated `want` in dynstr, or None.

        A string may start mid-blob: linkers suffix-merge, so `environ` lives
        inside `__environ`'s tail. Any offset spelling `want` followed by NUL
        is a valid string start, which is what makes repointing safe here.
        """
        blob = self.data[strtab["offset"]:strtab["offset"] + strtab["size"]]
        i = blob.find(want.encode() + b"\0")
        return None if i < 0 else i

    def repoint_symbol(self, old: str, new: str) -> bool:
        """Rename an undefined dynamic symbol by repointing st_name.

        Prefers an offset where `new` already lives, which touches no string
        bytes at all. Only falls back to shortening in place when it does not.
        """
        sym = self._dynsym()
        st = self.dynstr()
        if sym is None or st is None:
            return False

        entries = []
        for off in range(sym["offset"], sym["offset"] + sym["size"], 24):
            name_off = struct.unpack_from("<I", self.data, off)[0]
            if self.cstr(st, name_off) == old:
                entries.append((off, name_off))
        if not entries:
            return False

        existing = self._find_str_offset(st, new)
        if existing is not None:
            for off, _ in entries:
                struct.pack_into("<I", self.data, off, existing)
            return True

        if len(new) > len(old):
            raise ValueError(f"{self.path}: '{new}' is longer than '{old}'")
        _, used = self._string_offsets()
        for _, name_off in entries:
            clash = [o for o in used
                     if o in range(name_off + 1, name_off + len(old) + 1)]
            if clash:
                raise ValueError(
                    f"{self.path}: suffix-merged strings at {clash} overlap "
                    f"'{old}'; refusing to corrupt them")
            base = st["offset"] + name_off
            self.data[base:base + len(new)] = new.encode()
            self.data[base + len(new)] = 0
        return True

    def drop_version_need(self, soname: str) -> bool:
        """Unbind every symbol versioned against `soname`, then unlink its entry.

        Only the binding is removed, not the symbol: an unversioned reference
        resolves to the library's default version, which is what OHOS exports.
        """
        st = self.dynstr()
        vn = next((s for s in self.sections if s["type"] == SHT_GNU_VERNEED), None)
        vs = next((s for s in self.sections if s["type"] == SHT_GNU_VERSYM), None)
        if st is None or vn is None or vs is None:
            return False

        entries = []
        off = vn["offset"]
        while True:
            _, cnt, file_off, aux, nxt = struct.unpack_from("<HHIII", self.data, off)
            indices, a = [], off + aux
            for _ in range(cnt):
                _, _, other, _, anext = struct.unpack_from("<IHHII", self.data, a)
                indices.append(other)
                if anext == 0:
                    break
                a += anext
            entries.append((off, self.cstr(st, file_off), nxt, indices))
            if nxt == 0:
                break
            off += nxt

        k = next((i for i, e in enumerate(entries) if e[1] == soname), None)
        if k is None:
            return False
        _, _, nxt, indices = entries[k]

        for i in range(vs["size"] // 2):
            p = vs["offset"] + i * 2
            if struct.unpack_from("<H", self.data, p)[0] in indices:
                struct.pack_into("<H", self.data, p, 1)

        if k > 0:
            prev_off, _, prev_next, _ = entries[k - 1]
            struct.pack_into("<I", self.data, prev_off + 12, prev_next + nxt)
        else:
            for doff, tag, val in self.dyn_entries():
                if tag == DT_VERNEED:
                    struct.pack_into("<Q", self.data, doff + 8, val + nxt if nxt else 0)
                elif tag == DT_VERNEEDNUM:
                    struct.pack_into("<Q", self.data, doff + 8, len(entries) - 1)
            if nxt:
                for field, delta in (("addr", nxt), ("offset", nxt), ("size", -nxt)):
                    struct.pack_into("<Q", self.data, vn["hdr"] + {"addr": 16, "offset": 24, "size": 32}[field],
                                     vn[field] + delta)
        struct.pack_into("<I", self.data, vn["hdr"] + 44, len(entries) - 1)
        return True

    def save(self, dest: Path):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.data)


def is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def patch_lib(src: Path, dest: Path, libc_name: str, clear_soname: bool, log):
    elf = Elf(src)
    changed = elf.replace_needed(MUSL_NEEDED, libc_name)
    cleared = elf.clear_soname() if clear_soname else False
    aliased = [a for a in ENVIRON_ALIASES if elf.repoint_symbol(a, "environ")]
    # Unbind before renaming: both point at the same merged dynstr entry.
    unzlib = elf.drop_version_need(ZLIB_NEEDED) and elf.replace_needed(ZLIB_NEEDED, ZLIB_OHOS)
    elf.save(dest)
    bits = []
    if changed:
        bits.append(f"NEEDED->{libc_name}")
    if cleared:
        bits.append("SONAME cleared")
    if aliased:
        bits.append("environ aliases: " + ",".join(aliased))
    if unzlib:
        bits.append(f"NEEDED->{ZLIB_OHOS}, ZLIB versions unbound")
    log(f"  {dest.name:<28} {', '.join(bits) or 'unchanged'}")


def copy_tree(src: Path, dest: Path, log):
    """Copy a tree verbatim, keeping the names java.base expects."""
    count = 0
    for f in sorted(src.rglob("*")):
        if not f.is_file():
            continue
        target = dest / f.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, target)
        count += 1
    log(f"  {src.name}/ -> {count} files")
    return count


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, type=Path,
                    help="musl aarch64 OpenJDK 21 root (the dir holding lib/ and conf/)")
    ap.add_argument("--out", required=True, type=Path,
                    help="payload root; the java.home image is written to jdk/ beneath it")
    ap.add_argument("--libc-name", default="libc.so",
                    help="SONAME of the OHOS libc (default: libc.so)")
    ap.add_argument("--anchor-path",
                    default="/data/storage/el1/bundle/libs/arm64/jdk/lib/server/libjvm_real.so",
                    help="device path the anchor's DT_NEEDED must name; recorded for the build")
    ap.add_argument("--force", action="store_true", help="overwrite an existing payload")
    args = ap.parse_args()

    src, out = args.src, args.out
    log = lambda m: print(m, flush=True)

    if not (src / "lib" / "server" / "libjvm.so").is_file():
        sys.exit(f"!! {src} does not look like a JDK (no lib/server/libjvm.so)")
    if out.exists() and any(out.iterdir()):
        if not args.force:
            sys.exit(f"!! {out} is not empty; pass --force to overwrite")
        shutil.rmtree(out)

    jdk = out / "jdk"
    lib = jdk / "lib"
    server = lib / "server"

    log(f"== JVM payload from {src}")
    log(f"== libc SONAME target: {args.libc_name}")

    log("-- HotSpot")
    patch_lib(src / "lib/server/libjvm.so", server / "libjvm_real.so",
              args.libc_name, clear_soname=True, log=log)

    log("-- class library natives")
    shipped = 0
    for name in JDK_LIBS:
        s = src / "lib" / name
        if not s.is_file():
            log(f"  {name:<28} not in this JDK, skipping")
            continue
        patch_lib(s, lib / name, args.libc_name, clear_soname=False, log=log)
        shipped += 1
    if shipped == 0:
        sys.exit("!! no class-library natives were shipped")

    log("-- module image and tzdb")
    for name in ("modules", "tzdb.dat"):
        s = src / "lib" / name
        if not s.is_file():
            sys.exit(f"!! missing {s}")
        shutil.copyfile(s, lib / name)
        log(f"  {name:<12} {s.stat().st_size:,} bytes")

    jrt = src / "lib" / "jrt-fs.jar"
    if jrt.is_file():
        shutil.copyfile(jrt, lib / "jrt-fs.jar")
        log("  jrt-fs.jar")

    release = src / "release"
    if release.is_file():
        shutil.copyfile(release, jdk / "release")
        log("  release")

    log("-- java.home tree (conf/, security, jfr)")
    for d in CONF_DIRS:
        s = src / d
        if s.is_dir():
            copy_tree(s, jdk / d, log)
        else:
            log(f"  {d}/ absent, skipping")

    # HotSpot derives java.home by stripping three components from libjvm's own
    # path, then stats <java.home>/lib/modules -- inside JNI_CreateJavaVM, before
    # -Djava.home is even parsed. The image above is that directory, so the names
    # must be the real ones and nothing may be left for runtime to assemble.
    (out / "anchor-target.txt").write_text(args.anchor_path + "\n", encoding="utf-8")

    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    log(f"== payload ready: {out}  ({total / 1e6:.1f} MB)")
    log(f"== anchor DT_NEEDED must be: {args.anchor_path}")


if __name__ == "__main__":
    main()