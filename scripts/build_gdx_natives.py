#!/usr/bin/env python3
"""Cross-build libgdx.so and libgdx-freetype.so for aarch64-linux-ohos.

gdx's Pixmap, ETC1 and FreeType bindings are native. Without them the game cannot
start: Fonts.pixmapFromArgb alone goes straight into Gdx2DPixmap.

Upstream builds these with the gdx-jnigen Gradle plugin, which has no OHOS target.
The plugin's job is small enough to do directly: every native method in the Java
source carries its own C body in a trailing /* ... */ block, and a /*JNI ... */
block at the top of the class carries the includes. So the generated wrapper is
just the JNI signature with that body pasted in -- no type marshalling is invented
here, it is all written out in the Java file already.

FreeType itself is the submodule libgdx pins; the source list is copied from
extensions/gdx-freetype/build.gradle so the two stay in step.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBGDX = ROOT / "downloads" / "libgdx"
FT_SRC = LIBGDX / "extensions" / "gdx-freetype" / "jni" / "freetype"


def java_root(base: Path, marker: str) -> Path:
    """The directory that directly contains `com/` in a source tree.

    A source jar extracts with com/ at its root; the old sparse checkout kept
    the same files under gdx/. Accept either so old and fresh download trees
    both build.
    """
    for candidate in (base, base / "gdx", base / "core"):
        if (candidate / marker).is_dir():
            return candidate
    raise SystemExit(f"!! neither {base} nor gdx/ under it has {marker}")


GDX_JAVA = (java_root(ROOT / "downloads" / "gdx-src", "com/badlogic/gdx/graphics/g2d")
            / "com" / "badlogic" / "gdx")
FT_JAVA = (java_root(ROOT / "downloads" / "freetype-src",
                     "com/badlogic/gdx/graphics/g2d/freetype")
           / "com" / "badlogic" / "gdx" / "graphics" / "g2d" / "freetype")

NDK = ROOT / "sdk" / "ohos" / "23" / "native"
CC = NDK / "llvm" / "bin" / "clang.exe"
CXX = NDK / "llvm" / "bin" / "clang++.exe"
SYSROOT = NDK / "sysroot"
TARGET = "aarch64-linux-ohos"

# Copied from extensions/gdx-freetype/build.gradle (jnigen.cIncludes), minus
# base/ftxf86.c: FreeType 2.13 renamed it to ftpsprop.c and moved it inside
# ftbase.c's own #include list, so compiling it separately duplicates the symbols.
FT_SOURCES = """
base/ftsystem.c base/ftinit.c base/ftdebug.c base/ftbase.c base/ftbbox.c
base/ftglyph.c base/ftbdf.c base/ftbitmap.c base/ftcid.c base/ftfstype.c
base/ftgasp.c base/ftgxval.c base/ftmm.c base/ftotval.c base/ftpatent.c
base/ftpfr.c base/ftstroke.c base/ftsynth.c base/fttype1.c base/ftwinfnt.c
bdf/bdf.c cff/cff.c cid/type1cid.c pcf/pcf.c pfr/pfr.c sdf/sdf.c sfnt/sfnt.c
truetype/truetype.c type1/type1.c type42/type42.c winfonts/winfnt.c
raster/raster.c smooth/smooth.c
autofit/autofit.c cache/ftcache.c gzip/ftgzip.c lzw/ftlzw.c bzip2/ftbzip2.c
gxvalid/gxvalid.c otvalid/otvalid.c psaux/psaux.c pshinter/pshinter.c
psnames/psnames.c svg/svg.c
""".split()

JNI_TYPES = {
    "void": "void", "int": "jint", "long": "jlong", "boolean": "jboolean",
    "byte": "jbyte", "short": "jshort", "float": "jfloat", "double": "jdouble",
    "char": "jchar", "String": "jstring", "ByteBuffer": "jobject",
    "CharSequence": "jobject", "Object": "jobject",
}


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def jni_type(java_type: str) -> str:
    java_type = java_type.strip()
    if java_type.endswith("[]"):
        base = java_type[:-2]
        prim = {"int": "jintArray", "long": "jlongArray", "byte": "jbyteArray",
                "short": "jshortArray", "float": "jfloatArray", "double": "jdoubleArray",
                "boolean": "jbooleanArray", "char": "jcharArray"}
        return prim.get(base, "jobjectArray")
    return JNI_TYPES.get(java_type, "jobject")


def mangle(name: str) -> str:
    return name.replace("_", "_1").replace("$", "_00024")


def mask_comments_and_literals(text: str) -> str:
    """Blank out comments and literals, keeping every offset intact, so brace
    depth can be counted without a string or a comment throwing it off."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    j += 1
                    break
                j += 1
            for k in range(i, min(j, n)):
                out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out)


def class_stack_events(masked: str):
    """(offset, tuple-of-enclosing-class-names) after every brace."""
    events = []
    depth = 0
    stack = []
    pending = None
    for m in re.finditer(r"\b(?:class|interface)\s+(\w+)|[{}]", masked):
        tok = m.group(0)
        if tok.startswith("class") or tok.startswith("interface"):
            pending = m.group(1)
        elif tok == "{":
            depth += 1
            if pending is not None:
                stack.append((depth, pending))
                pending = None
            events.append((m.end(), tuple(name for _, name in stack)))
        else:
            while stack and stack[-1][0] == depth:
                stack.pop()
            depth -= 1
            events.append((m.end(), tuple(name for _, name in stack)))
    return events


def enclosing(events, offset: int):
    names = ()
    for pos, snapshot in events:
        if pos > offset:
            break
        names = snapshot
    return names


NATIVE_RE = re.compile(
    r"\b(?:native\s+(?:static\s+)?|static\s+native\s+)"
    r"([\w.\[\]]+)\s+(\w+)\s*\(([^)]*)\)\s*(?:/\*-\{.*?\}-\*/\s*)?;\s*/\*(MANUAL)?(.*?)\*/",
    re.DOTALL)
JNI_BLOCK_RE = re.compile(r"/\*JNI(.*?)\*/", re.DOTALL)
PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)

SIG_PRIM = {"void": "V", "int": "I", "long": "J", "boolean": "Z", "byte": "B",
            "short": "S", "float": "F", "double": "D", "char": "C"}
SIG_CLASS = {"Buffer": "java/nio/Buffer", "ByteBuffer": "java/nio/ByteBuffer",
             "String": "java/lang/String", "Object": "java/lang/Object",
             "CharSequence": "java/lang/CharSequence"}


def arg_signature(java_type: str) -> str:
    java_type = java_type.strip()
    arrays = ""
    while java_type.endswith("[]"):
        arrays += "["
        java_type = java_type[:-2]
    if java_type in SIG_PRIM:
        return arrays + SIG_PRIM[java_type]
    return arrays + "L" + SIG_CLASS[java_type] + ";"


def mangle_signature(sig: str) -> str:
    return (sig.replace("_", "_1").replace(";", "_2")
               .replace("[", "_3").replace("/", "_"))


def generate(java_file: Path, out_cpp: Path, marshal: bool = False) -> int:
    """marshal=False pastes the body against raw JNI types, which is what
    Gdx2DPixmap writes -- it calls GetDirectBufferAddress itself. Every other
    class here casts its parameters straight to a pointer, so marshal=True
    hands it one."""
    text = java_file.read_text(encoding="utf-8")
    pkg = PACKAGE_RE.search(text)
    if not pkg:
        fail(f"no package declaration in {java_file}")
    package = pkg.group(1)

    # BufferUtils carries a second /*JNI*/ block half way down holding the
    # templates its later bodies call; every block has to precede the wrappers.
    includes = "\n".join(m.group(1).strip() for m in JNI_BLOCK_RE.finditer(text))

    masked = mask_comments_and_literals(text)
    events = class_stack_events(masked)

    chunks = [f"// Generated from {java_file.name} by scripts/build_gdx_natives.py.",
              "// The bodies are the ones written in the Java source, verbatim.",
              "#include <jni.h>", includes, "",
              # The JVM looks these up by their unmangled C names.
              'extern "C" {', ""]
    matches = list(NATIVE_RE.finditer(text))
    names = {}
    for m in matches:
        names[m.group(2)] = names.get(m.group(2), 0) + 1

    count = 0
    for m in matches:
        ret, name, params, _manual, body = m.groups()
        classes = enclosing(events, m.start())
        if not classes:
            fail(f"{name}: no enclosing class found")
        # Natives are reached through the class, never an instance.
        args = ["JNIEnv* env", "jclass clazz"]
        prologue, releases, sig = [], [], []
        for param in params.split(","):
            param = param.strip()
            if not param:
                continue
            parts = param.rsplit(None, 1)
            if len(parts) != 2:
                fail(f"{name}: cannot parse parameter '{param}'")
            jtype, pname = parts
            sig.append(arg_signature(jtype))
            if not marshal:
                args.append(f"{jni_type(jtype)} {pname}")
                continue
            base = jtype[:-2] if jtype.endswith("[]") else jtype
            if jtype.endswith("[]"):
                args.append(f"{jni_type(jtype)} {pname}_obj")
                scalar = jni_type(base)
                prologue.append(f"{scalar}* {pname} = ({scalar}*)env->GetPrimitiveArrayCritical({pname}_obj, 0);")
                releases.append(f"env->ReleasePrimitiveArrayCritical({pname}_obj, {pname}, 0);")
            elif base.endswith("Buffer"):
                args.append(f"jobject {pname}_obj")
                prologue.append(f"char* {pname} = (char*)env->GetDirectBufferAddress({pname}_obj);")
            else:
                args.append(f"{jni_type(jtype)} {pname}")
        # Mangle each identifier separately: the separators between package
        # segments and classes are plain '_', while a literal '_' inside an
        # identifier becomes _1. Nested classes keep their '$' until mangling
        # turns it into _00024.
        parts = package.split(".") + ["$".join(classes), name]
        binary = "Java_" + "_".join(mangle(p) for p in parts)
        if names[name] > 1:
            # Overloads are only reachable by the long name; a short name would
            # bind every one of them to whichever wrapper the JVM found first.
            binary += "__" + mangle_signature("".join(sig))
        chunks.append(f"JNIEXPORT {jni_type(ret)} JNICALL {binary}({', '.join(args)}) {{")
        chunks += prologue
        if releases:
            # The bodies return from the middle, so the release cannot just be
            # appended -- run the body as a lambda and release after it.
            if ret == "void":
                chunks.append("[&]() {")
                chunks.append(body.strip("\n"))
                chunks.append("}();")
            else:
                chunks.append(f"{jni_type(ret)} __result = [&]() -> {jni_type(ret)} {{")
                chunks.append(body.strip("\n"))
                chunks.append("}();")
            chunks += releases
            if ret != "void":
                chunks.append("return __result;")
        else:
            chunks.append(body.strip("\n"))
        chunks.append("}\n")
        count += 1

    if count == 0:
        fail(f"no native methods found in {java_file}")
    chunks.append('}  // extern "C"')
    out_cpp.parent.mkdir(parents=True, exist_ok=True)
    out_cpp.write_text("\n".join(chunks), encoding="utf-8")
    return count


def run(cmd, log: Path) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write("\n$ " + " ".join(str(c) for c in cmd) + "\n")
        f.flush()
        p = subprocess.run([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        fail(f"command failed ({p.returncode}), see {log}")


def base_flags(include_dirs):
    flags = [f"--target={TARGET}", f"--sysroot={SYSROOT}", "-fPIC", "-O2", "-fvisibility=hidden"]
    for d in include_dirs:
        flags += ["-I", str(d)]
    return flags


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "gdx-natives")
    args = ap.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    gen = out / "generated"
    log = out / "build.log"
    log.write_text("", encoding="utf-8")

    for path in (CC, CXX, SYSROOT, FT_SRC / "src"):
        if not path.exists():
            fail(f"missing {path}")

    # ---- libgdx.so -------------------------------------------------------
    n = 0
    n += generate(GDX_JAVA / "graphics" / "g2d" / "Gdx2DPixmap.java", gen / "Gdx2DPixmap.cpp")
    n += generate(GDX_JAVA / "graphics" / "glutils" / "ETC1.java", gen / "ETC1.cpp", marshal=True)
    n += generate(GDX_JAVA / "utils" / "BufferUtils.java", gen / "BufferUtils.cpp", marshal=True)
    n += generate(GDX_JAVA / "math" / "Matrix4.java", gen / "Matrix4.cpp", marshal=True)
    print(f"  gdx JNI wrappers      {n}")

    gdx_inc = [LIBGDX / "gdx" / "jni", ROOT / "runtime" / "cpp" / "jni"]
    cflags = base_flags(gdx_inc)
    objs = []
    for src, compiler, extra in [
        (LIBGDX / "gdx" / "jni" / "gdx2d" / "gdx2d.c", CC, []),
        (LIBGDX / "gdx" / "jni" / "etc1" / "etc1_utils.cpp", CXX, []),
        (gen / "Gdx2DPixmap.cpp", CXX, []),
        (gen / "ETC1.cpp", CXX, []),
        (gen / "BufferUtils.cpp", CXX, []),
        (gen / "Matrix4.cpp", CXX, []),
    ]:
        obj = out / (src.stem + ".o")
        run([compiler] + cflags + extra + ["-c", str(src), "-o", str(obj)], log)
        objs.append(obj)
    run([CXX] + cflags + ["-shared", "-o", str(out / "libgdx.so")]
        + [str(o) for o in objs] + ["-lm"], log)
    print(f"  libgdx.so             {(out / 'libgdx.so').stat().st_size / 1e3:.0f} kB")

    # ---- libgdx-freetype.so ---------------------------------------------
    n = generate(FT_JAVA / "FreeType.java", gen / "FreeType.cpp", marshal=True)
    print(f"  freetype JNI wrappers {n}")

    ft_inc = [FT_SRC / "include", ROOT / "runtime" / "cpp" / "jni"]
    ftflags = base_flags(ft_inc) + ["-DFT2_BUILD_LIBRARY"]
    objs = []
    for rel in FT_SOURCES:
        src = FT_SRC / "src" / rel
        if not src.exists():
            fail(f"freetype source missing: {src}")
        obj = out / "ft" / (rel.replace("/", "_")[:-2] + ".o")
        obj.parent.mkdir(parents=True, exist_ok=True)
        run([CC] + ftflags + ["-c", str(src), "-o", str(obj)], log)
        objs.append(obj)
    obj = out / "FreeType.o"
    run([CXX] + ftflags + ["-c", str(gen / "FreeType.cpp"), "-o", str(obj)], log)
    objs.append(obj)
    run([CXX] + ftflags + ["-shared", "-o", str(out / "libgdx-freetype.so")]
        + [str(o) for o in objs] + ["-lm"], log)
    print(f"  libgdx-freetype.so    {(out / 'libgdx-freetype.so').stat().st_size / 1e3:.0f} kB")

    print(f"\n  {out}")


if __name__ == "__main__":
    main()