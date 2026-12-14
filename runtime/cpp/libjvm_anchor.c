/* libjvm.so -- an ANCHOR, not a JVM.
 *
 * Every JDK library sitting next to it (libjava, libnet, libnio...) declares a
 * DT_NEEDED on the bare name "libjvm.so", and the linker only searches the HAP's
 * flat native-lib directory <bundle>/libs/arm64/. The real HotSpot lives at
 * <bundle>/libs/arm64/jdk/lib/server/libjvm_real.so and cannot be moved onto that
 * search path: HotSpot derives java.home by stripping three components from its
 * own location, and then wants <java.home>/lib/modules to exist.
 *
 * So this tiny library sits ON the search path to make "libjvm.so" resolvable.
 * It does not load the real JVM itself -- the build links it against a stub whose
 * SONAME is the device path of libjvm_real.so, with --no-as-needed so the
 * dependency survives. The real JVM arrives through the anchor's dependency
 * chain. jvm.c dlopens the ANCHOR by full path.
 *
 * It also carries the strong symbols a musl-linked OpenJDK and a glibc-linked
 * LWJGL expect but the OHOS sysroot does not export. Without them dlopen of the
 * anchor fails before any of this matters. scripts/audit_symbols.py is what
 * enumerates them; re-run it whenever the JDK, LWJGL or SDK version moves.
 */

#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/types.h>

/* Exported so this is a structurally valid shared object with a non-empty
 * dynamic symbol table, and so there is something to dlsym to prove which
 * library actually got loaded. */
__attribute__((visibility("default")))
int libjvm_anchor_present(void)
{
    return 0x4a564d;   /* "JVM" */
}

/* ---------------------------------------------------------------------------
 * musl -> OHOS symbol shim
 *
 * Only strong undefined symbols need this. Weak ones (_ITM_*, __cxa_pure_virtual,
 * collector_func_load, the environ aliases) bind to NULL harmlessly, and the
 * environ aliases are repointed at `environ` by prep_jdk.py instead of being
 * shimmed -- a second pointer would desync the moment setenv reallocates.
 * ------------------------------------------------------------------------ */

/* musl returns NULL here when the process is setuid/setgid, so that a caller
 * cannot be handed an environment variable an attacker planted. An OHOS app is
 * never setuid, so plain getenv is the correct answer, not a weakening. */
__attribute__((visibility("default")))
char *secure_getenv(const char *name)
{
    return getenv(name);
}

/* XPG strerror_r: always NUL-terminates, ERANGE when it had to truncate.
 * OHOS musl exports the GNU flavour under this name's sibling, so spelling out
 * the XPG contract here is what libjava.so actually asked for. */
__attribute__((visibility("default")))
int __xpg_strerror_r(int errnum, char *buf, size_t buflen)
{
    if (buf == NULL || buflen == 0) return ERANGE;
    const char *s = strerror(errnum);
    size_t n = strlen(s);
    if (n >= buflen) {
        memcpy(buf, s, buflen - 1);
        buf[buflen - 1] = '\0';
        return ERANGE;
    }
    memcpy(buf, s, n + 1);
    return 0;
}

/* OHOS keeps no utmp/wtmp database, so there are no login records to walk.
 * "no entries" is the truthful answer, and HotSpot treats it as such. The
 * struct is never dereferenced because the return is always NULL, so it does
 * not need a definition -- utmpx.h is not in the OHOS sysroot. */
struct utmpx;

__attribute__((visibility("default")))
void setutxent(void)
{
}

__attribute__((visibility("default")))
struct utmpx *getutxent(void)
{
    return NULL;
}

/* HotSpot asks for RTLD_DI_LINKMAP to name the library backing an address.
 * OHOS musl has no dlinfo, and a link_map cannot be synthesised from dladdr
 * output. Reporting failure lets HotSpot take its dladdr fallback, which
 * degrades crash-report symbolication but nothing else. */
__attribute__((visibility("default")))
int dlinfo(void *handle, int request, void *info)
{
    (void)handle; (void)request; (void)info;
    errno = ENOTSUP;
    return -1;
}

/* ---------------------------------------------------------------------------
 * glibc -> OHOS symbol shim, for LWJGL's prebuilt liblwjgl.so.
 *
 * LWJGL ships no OHOS build, but its linux-arm64 native is plain C and needs
 * only these six glibc names. Building LWJGL from source would otherwise be
 * the only way in. scripts/prep_lwjgl.py rewrites its DT_NEEDED onto libc.so;
 * this is the other half. Re-run scripts/audit_symbols.py after an LWJGL bump.
 * ------------------------------------------------------------------------ */

__attribute__((visibility("default")))
unsigned long __getauxval(unsigned long type)
{
    return getauxval(type);
}

__attribute__((visibility("default")))
ssize_t __getdelim(char **lineptr, size_t *n, int delim, FILE *stream)
{
    return getdelim(lineptr, n, delim, stream);
}

/* The __isoc99_* names are glibc's C99-conformant scanf family, which is what
 * musl's plain scanf already is. Variadic arguments cannot be forwarded as
 * `...`, so each one goes through the va_list form. */
__attribute__((visibility("default")))
int __isoc99_fscanf(FILE *stream, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vfscanf(stream, fmt, ap);
    va_end(ap);
    return r;
}

__attribute__((visibility("default")))
int __isoc99_sscanf(const char *s, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vsscanf(s, fmt, ap);
    va_end(ap);
    return r;
}

__attribute__((visibility("default")))
int __isoc99_vsscanf(const char *s, const char *fmt, va_list ap)
{
    return vsscanf(s, fmt, ap);
}

/* On LP64 glibc, fcntl64 is fcntl. Every fcntl command takes at most one extra
 * argument, and the AArch64 varargs ABI widens it to a full slot, so reading it
 * as a pointer and passing it on preserves the value for both int and pointer
 * commands. */
__attribute__((visibility("default")))
int fcntl64(int fd, int cmd, ...)
{
    va_list ap;
    va_start(ap, cmd);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    return fcntl(fd, cmd, arg);
}