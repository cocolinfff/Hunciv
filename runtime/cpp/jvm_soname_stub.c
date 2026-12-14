/* Link-time only, never shipped.
 *
 * Its SONAME is set by CMake to the device path of the real libjvm_real.so.
 * Linking the anchor against this makes the linker write that path into the
 * anchor's DT_NEEDED, which is how the real HotSpot gets pulled in at runtime.
 * The body is irrelevant; only the SONAME matters.
 */
__attribute__((visibility("default")))
int hunciv_jvm_soname_stub(void)
{
    return 0;
}