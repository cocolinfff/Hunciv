# Bootstrap layer for Unciv on HarmonyOS PC.
#
# Derived from MindustryArkCore (GPL-2.0-only); see NOTICE.md.
#
# Two ways in:
#   hvigor  -- externalNativeOptions points here, PACKAGE_FIND_FILE is set.
#   cmake   -- standalone, for verifying the cross-build without DevEco:
#              cmake -S runtime/cpp -B build/native \
#                -DCMAKE_TOOLCHAIN_FILE=<sdk>/native/build/cmake/ohos.toolchain.cmake \
#                -DOHOS_ARCH=arm64-v8a -DSDL3_SOURCE_DIR=third_party/SDL
cmake_minimum_required(VERSION 3.13)
project(HuncivBootstrap C)

set(NATIVERENDER_ROOT_PATH ${CMAKE_CURRENT_SOURCE_DIR})

if(DEFINED PACKAGE_FIND_FILE)
    include(${PACKAGE_FIND_FILE})
endif()

# SDL3 lives outside this tree: upstream main plus the six modified OpenHarmony
# files. Keeping it out-of-tree means the assembled source stays auditable
# against upstream instead of being forked into this repo.
if(NOT DEFINED SDL3_SOURCE_DIR)
    get_filename_component(SDL3_SOURCE_DIR
        "${NATIVERENDER_ROOT_PATH}/../../third_party/SDL" ABSOLUTE)
endif()
if(NOT EXISTS "${SDL3_SOURCE_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "SDL3 source not found at ${SDL3_SOURCE_DIR}; "
                        "assemble it first (see scripts/fetch_sources.py)")
endif()

# Only the drivers this port actually uses. Everything else is dead weight in
# the HAP and, for the X11/Wayland/Windows video drivers, link-time failures.
set(SDL_SHARED ON CACHE BOOL "" FORCE)
set(SDL_STATIC OFF CACHE BOOL "" FORCE)
set(SDL_TEST_LIBRARY OFF CACHE BOOL "" FORCE)
set(SDL_TESTS OFF CACHE BOOL "" FORCE)
set(SDL_INSTALL OFF CACHE BOOL "" FORCE)
set(SDL_DISABLE_INSTALL ON CACHE BOOL "" FORCE)
set(SDL_VIDEO ON CACHE BOOL "" FORCE)
set(SDL_VIDEO_OPENHARMONY ON CACHE BOOL "" FORCE)
set(SDL_OPENGL ON CACHE BOOL "" FORCE)
set(SDL_OPENGLES ON CACHE BOOL "" FORCE)
set(SDL_VULKAN OFF CACHE BOOL "" FORCE)
set(SDL_RENDER OFF CACHE BOOL "" FORCE)
set(SDL_HAPTIC OFF CACHE BOOL "" FORCE)
set(SDL_SENSOR OFF CACHE BOOL "" FORCE)
set(SDL_CAMERA OFF CACHE BOOL "" FORCE)
set(SDL_JOYSTICK OFF CACHE BOOL "" FORCE)
set(SDL_HIDAPI OFF CACHE BOOL "" FORCE)
set(SDL_POWER OFF CACHE BOOL "" FORCE)
# SDL_LIBC=ON means "use the system libc". OFF selects SDL's freestanding
# fallbacks and skips the header probes, so HAVE_STDIO_H stays undefined and
# SDL_iostream.c loses errno.h. It must be ON here.
set(SDL_LIBC ON CACHE BOOL "" FORCE)
set(SDL_GCC_ATOMICS ON CACHE BOOL "" FORCE)
# SVE2 assembly is what SIGILLs on some Kirin parts; the JVM side is pinned with
# -XX:UseSVE=0 for the same reason. Keep both off.
set(SDL_ARMSVE2 OFF CACHE BOOL "" FORCE)
set(SDL_ASSEMBLY OFF CACHE BOOL "" FORCE)

add_subdirectory("${SDL3_SOURCE_DIR}" "${CMAKE_CURRENT_BINARY_DIR}/SDL3" EXCLUDE_FROM_ALL)

# One plain libSDL3.so, no versioned aliases. The HAP lib dir is flat and the
# game's LWJGL binds SDL by the bare name, so a versioned SONAME here would give
# the loader two names for one library and split the hint/event state in two.
set_target_properties(SDL3-shared PROPERTIES
    OUTPUT_NAME "SDL3" SUFFIX ".so" NO_SONAME ON
    SKIP_BUILD_RPATH ON)
set_property(TARGET SDL3-shared PROPERTY VERSION)
set_property(TARGET SDL3-shared PROPERTY SOVERSION)
target_link_options(SDL3-shared PRIVATE "LINKER:-soname,libSDL3.so")

add_library(main SHARED
    globals.h main.c paths.c jvm.c game.c plan.c bridge.c execmem.c napi_init.c)
target_compile_definitions(main PRIVATE _GNU_SOURCE)
target_include_directories(main PRIVATE
    ${NATIVERENDER_ROOT_PATH} ${NATIVERENDER_ROOT_PATH}/jni)
target_link_libraries(main PUBLIC SDL3::SDL3 dl hilog_ndk.z ability_runtime ace_napi.z)
set_target_properties(main PROPERTIES SKIP_BUILD_RPATH ON)

# ---------------------------------------------------------------------------
# The anchor.
#
# libjava.so and friends declare DT_NEEDED on the bare name "libjvm.so", which
# the linker resolves only in the HAP's flat lib dir. The real HotSpot cannot
# live there (it derives java.home from its own path), so the anchor sits on the
# search path and pulls the real one in through its own dependency chain.
#
# The trick: link the anchor against a stub whose SONAME *is* the device path of
# libjvm_real.so. The linker then records that path as the anchor's DT_NEEDED,
# with no post-hoc ELF patching. --no-as-needed keeps the dependency even though
# the anchor uses no symbol from it. The stub is a link-time artifact only and
# is never shipped.
# ---------------------------------------------------------------------------
set(ANCHOR_TARGET "/data/storage/el1/bundle/libs/arm64/jdk/lib/server/libjvm_real.so"
    CACHE STRING "Device path of the real HotSpot that the anchor must pull in")

add_library(jvm_soname_stub SHARED jvm_soname_stub.c)
# NO_SONAME stops CMake emitting its own -soname (it derives one from OUTPUT_NAME
# and ignores the SONAME property), so ours is the only one on the link line.
set_target_properties(jvm_soname_stub PROPERTIES
    NO_SONAME ON
    OUTPUT_NAME "jvm_soname_stub")
target_link_options(jvm_soname_stub PRIVATE "LINKER:-soname,${ANCHOR_TARGET}")

add_library(jvm SHARED libjvm_anchor.c)
set_target_properties(jvm PROPERTIES OUTPUT_NAME "jvm")
target_link_options(jvm PRIVATE "LINKER:--no-as-needed")
target_link_libraries(jvm PRIVATE jvm_soname_stub)
# The build-tree rpath would otherwise be baked into a library that ships to a
# device where that path does not exist.
set_target_properties(jvm PROPERTIES SKIP_BUILD_RPATH ON)