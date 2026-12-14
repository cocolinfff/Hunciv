//
// Created on 2026/10/16.
//
// Node APIs are not fully supported. To solve the compilation error of the interface cannot be found,
// please include "napi/native_api.h".
#include <dlfcn.h>       // dlopen / dlsym
#include <errno.h>
#include <fcntl.h>       // open / O_RDONLY
#include <stdbool.h>
#include <string.h>      // strerror / strcmp
#include <sys/stat.h>    // mkdir / stat
#include <unistd.h>      // read / write / close / unlink
#include "globals.h"

/* JNI_CreateJavaVM 走 dlsym 取，不链接 —— JVM 是 dlopen 出来的。
 * jni.h 只提供类型，所以签名要在这里自己写一份。 */
typedef jint (*CreateJavaVM_t)(JavaVM **pvm, void **penv, void *args);

/* JVM 可能往这些字符串里写，所以它们必须可修改，不能是字符串字面量。
 * 全部 static：只在本文件使用，且进程内只有一份。
 *  这些是定长缓冲区，拼的时候一律用 SDL_snprintf 并检查截断 ——
 *    截断后的选项在 JVM 侧表现为「某个开关没生效」，不报错。 */
static char opt_classpath[1024];   /* 补丁 jar + 游戏 jar + 三个 LWJGL + helper */
static char opt_home[512];
static char opt_tmpdir[512];
static char opt_libpath[512];
static char opt_encoding[512];
static char opt_headless[512];
static char opt_bootlib[512];
static char opt_errfile[512];
static char opt_heap[512];
static char opt_unsve[512];
static char opt_sve[512];
static char opt_osname[512];
static char opt_userhome[512];
static char opt_userdir[512];
static char opt_lwjglpath[512];
static char opt_mobile[512];
static char opt_modsdir[512];
static char opt_glexplicit[64];
static char opt_nohash[64];

/* 检查路径是否为 ELF 文件（目录内 .so 也可能是 jimage） */
static bool is_elf(const char *path)
{
    int fd = open(path, O_RDONLY);
    if (fd < 0) return false;
    unsigned char m[4];
    ssize_t n = read(fd, m, 4);
    close(fd);
    return n == 4 && m[0] == 0x7f && m[1] == 'E' && m[2] == 'L' && m[3] == 'F';
}

/* dlopen 辅助：把成败与失败原因各打一行。
 * 「Error loading X: (needed by Y)」对「链条哪一环断了」是含糊的，
 * 所以每个库分开问、用各自的 dlerror() 打印答案。 */
static bool try_dlopen(const char *path, const char *label)
{
    errno = 0;
    void *h = dlopen(path, RTLD_LAZY | RTLD_GLOBAL);
    if (h) {
        SDL_Log("   OK  %-28s %s", label, path);
        return true;
    }
    SDL_Log("   NO  %-28s %s", label, path);
    SDL_Log("        dlerror: %s   errno=%d (%s)", dlerror(), errno, strerror(errno));
    return false;
}

/* 预加载 Unciv 侧原生库并标记已加载，阻止 LibGDX 自己的加载器重复操作。
 * GdxNativesLoader 会把 libgdx 解到 java.io.tmpdir 再对副本 System.load，而副本
 * 无法 dlopen（可写区不可执行，只有 bundle 可执行），所以改为启动前从这里加载。
 * HarmonyLauncher 随后置 GdxNativesLoader.disableNativesLoading = true。
 * 失败时不中止启动（让游戏报告更精确的错误），只有加载成功后才标记，防止半状态。 */
static void preload_unciv_natives(JNIEnv *env)
{
    static const char *keys[]  = { "gdx", "gdx-freetype", "openal" };
    static const char *files[] = { "libgdx.so",
                                   "libgdx-freetype.so",
                                   "libopenal.so" };
    const unsigned N = sizeof(keys) / sizeof(keys[0]);

    /* 通过自定义 NativeLoader 加载，避免把库注册到错误的类加载器上。
     * System.load 是 @CallerSensitive 的：经 JNI 直接调它没有调用者栈帧，
     * 库会落在 bootstrap loader 上，游戏的类看不见它的符号。 */
    jclass helper = (*env)->FindClass(env, "com/unciv/app/harmonyos/NativeLoader");
    if (!helper) {
        SDL_Log(" !! com.unciv.app.harmonyos.NativeLoader is not on the classpath");
        if ((*env)->ExceptionCheck(env)) (*env)->ExceptionDescribe(env);
        if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
        return;
    }
    jmethodID loadm = (*env)->GetStaticMethodID(env, helper, "load",
                            "(Ljava/lang/String;)V");
    jmethodID markm = (*env)->GetStaticMethodID(env, helper, "markLoaded",
                            "(Ljava/lang/String;)V");
    if (!loadm || !markm) {
        SDL_Log(" !! NativeLoader does not have the methods this expects");
        return;
    }

    SDL_Log(" --- Unciv natives, preloaded from the bundle ---");

    /* ArkTS 已经 dlopen 过 libmain.so（import 'libmain.so'），但 JVM 不认 dlopen ——
     * 原生方法只在本类加载器登记过的库里找符号。不经 System.load 再登记一次，
     * HarmonyBridge 的四个 native 方法一调就是 UnsatisfiedLinkError。 */
    {
        char self[512];
        SDL_snprintf(self, sizeof(self), "%s/libmain.so", g_libroot);
        (*env)->CallStaticVoidMethod(env, helper, loadm, (*env)->NewStringUTF(env, self));
        if ((*env)->ExceptionCheck(env)) {
            SDL_Log("   libmain.so could not be registered with the game classloader");
            (*env)->ExceptionDescribe(env);
            (*env)->ExceptionClear(env);
        }
    }

    for (unsigned i = 0; i < N; i++) {
        char path[512];
        SDL_snprintf(path, sizeof(path), UNCIV_LIBS "/%s", files[i]);

        struct stat st;
        if (stat(path, &st) != 0) {
            SDL_Log("   %-30s not shipped, skipping", files[i]);
            continue;
        }

        (*env)->CallStaticVoidMethod(env, helper, loadm,
                                     (*env)->NewStringUTF(env, path));
        if ((*env)->ExceptionCheck(env)) {
            SDL_Log("   %-30s LOAD FAILED", files[i]);
            (*env)->ExceptionDescribe(env);
            (*env)->ExceptionClear(env);
            continue;                    /* 不标记，保持一致性 */
        }

        (*env)->CallStaticVoidMethod(env, helper, markm,
                                     (*env)->NewStringUTF(env, keys[i]));
        if ((*env)->ExceptionCheck(env)) {
            SDL_Log("   %-30s loaded, but could not be marked", files[i]);
            (*env)->ExceptionDescribe(env);
            (*env)->ExceptionClear(env);
            continue;
        }
        SDL_Log("   %-30s loaded and marked as \"%s\"", files[i], keys[i]);
    }
    SDL_Log(" --- end Unciv natives ---");
}

/* 只加载锚 libjvm.so。它必须最先加载且 RTLD_GLOBAL —— 其它 JDK 库的裸名
 * DT_NEEDED 要靠它解析，而真正的 JVM 是经它的依赖链被拉进来的。 */
static void load_anchor_only(void)
{
    SDL_Log(" --- dlopen diagnostics ---");
    try_dlopen("libSDL3.so", "control: SDL3");
    try_dlopen(g_anchor, "anchor libjvm.so");
    SDL_Log(" --- end dlopen diagnostics ---");
}

/* java.home 就是 bundle 里的 jdk/，一个字节都不搬。
 * HotSpot 在 JNI_CreateJavaVM 内部 stat <java.home>/lib/modules，失败就
 * vm_exit_during_initialization —— 进程当场停死，不留日志也不留返回码。
 * 所以先自己查一遍，把那种沉默的失败换成一个能显示给玩家的退出码。 */
static int check_java_home(void)
{
    struct stat sb;
    if (stat(MODULE_IMAGE, &sb) != 0) {
        SDL_Log(" !! missing %s (%s)", MODULE_IMAGE, strerror(errno));
        SDL_Log("    HotSpot derives java.home from libjvm's own path and wants this exact name");
        SDL_Log("    check nativeLib.collectAllLibs in host/entry/build-profile.json5");
        return 3;
    }
    SDL_Log("   %-46s %lld bytes", MODULE_IMAGE, (long long)sb.st_size);

    if (stat(TZDB_IMAGE, &sb) != 0) {
        SDL_Log(" !! missing %s (%s)", TZDB_IMAGE, strerror(errno));
        return 4;
    }
    SDL_Log("   %-46s %lld bytes", TZDB_IMAGE, (long long)sb.st_size);

    if (stat(JAVA_SECURITY, &sb) != 0) {
        SDL_Log(" !! missing %s (%s)", JAVA_SECURITY, strerror(errno));
        SDL_Log("    without it no class can be defined at runtime");
    }
    return 0;
}



/* 启动链主干。返回值是 main() 的退出码：
 *   1 锚库 dlopen 失败
 *   2 找不到 JNI_CreateJavaVM
 *   3 补丁 jar 不在包里
 *   4 补丁 jar 不是合法 jar
 *   5 没有游戏 jar
 *   6 JVM 创建失败
 *   9~12 游戏入口没起来（由 launch_game 返回，原样透传）
 *   0 成功（含 dev_nogame 那种「只起 JVM 就停」）
 * 分档 C：编排重写。前身的 14 处探针调用全部去掉，取值全部改读 g_plan。 */
int start_jvm(void)
{
    /* 确定要加载的游戏 jar。没有游戏则不创建 VM —— 若走到这里说明绕过了界面
     * （如 `aa start` 直接拉起），明确失败比留下一个无用的 VM 更可取。 */
    if (!resolve_game_jar()) {
        SDL_Log(" !! no game jar: the launcher passed none and the package ships none");
        SDL_Log("    refusing to create the JVM");
        return 5;
    }

    int homeok = check_java_home();
    if (homeok != 0) return homeok;
    load_anchor_only();

    /* 使用 RTLD_LAZY 而非 RTLD_NOW：libjvm.so 有未定义强符号 __cxa_thread_atexit，
     * 本平台无任何模块提供此符号，RTLD_NOW 永不可能成功。懒绑定要到首次调用才解析。 */
    SDL_Log(" dlopen(%s)", g_anchor);
    void *h = dlopen(g_anchor, RTLD_LAZY | RTLD_GLOBAL);
    if (!h) {
        SDL_Log(" !! RTLD_LAZY failed: %s", dlerror());
        SDL_Log("    retrying with RTLD_NOW ...");
        h = dlopen(g_anchor, RTLD_NOW | RTLD_GLOBAL);
        if (!h) SDL_Log("    RTLD_NOW also failed: %s", dlerror());
    }
    if (!h) return 1;
    SDL_Log("   -> handle = %p", h);

    CreateJavaVM_t create = (CreateJavaVM_t)dlsym(h, "JNI_CreateJavaVM");
    if (!create) {
        SDL_Log(" !! JNI_CreateJavaVM not found: %s", dlerror());
        return 2;
    }
    SDL_Log("   -> JNI_CreateJavaVM = %p", (void *)create);

    /* classpath：helper 排最前 —— NativeLoader 必须在任何原生库加载之前就可达。
     * 第二件是随包分发的 Unciv fat jar，LWJGL 的 Java 侧也在其中，
     * 所以不再有单独的 lwjgl jar 目录，只有 natives 住在 LWJGL_LIBS。
     * 没有补丁 jar：core/ 零改动，不存在需要抢先命中的覆盖类。 */
    SDL_snprintf(opt_classpath, sizeof(opt_classpath),
                 "-Djava.class.path=%s:%s", HELPER_JAR, g_plan.game_jar);

    /* bundle 库目录放在最前：bundle 内有两份 libSDL3.so，XComponent 加载顶层那份，
     * LWJGL 加载另一份会导致窗口创建失败，必须优先用 bundle 顶层路径。 */
    SDL_snprintf(opt_lwjglpath, sizeof(opt_lwjglpath),
                 "-Dorg.lwjgl.librarypath=%s:%s:%s", BUNDLE_LIBS, LWJGL_LIBS, UNCIV_LIBS);

    /* HotSpot 自己也会从 libjvm 的位置剥三层推出同一个值，而且推得比这条选项早。
     * 显式写一遍只为让选项表自解释。 */
    SDL_snprintf(opt_home,      sizeof(opt_home),      "-Djava.home=%s", g_jdkhome);
    SDL_snprintf(opt_tmpdir,    sizeof(opt_tmpdir),    "-Djava.io.tmpdir=%s", g_tmp_dir);
    SDL_snprintf(opt_libpath,   sizeof(opt_libpath),   "-Djava.library.path=%s/server:%s", g_jdklib, g_jdklib);
    SDL_strlcpy(opt_encoding,   "-Dfile.encoding=UTF-8", sizeof(opt_encoding));
    SDL_strlcpy(opt_headless,   "-Djava.awt.headless=true", sizeof(opt_headless));
    SDL_snprintf(opt_bootlib,   sizeof(opt_bootlib), "-Dsun.boot.library.path=%s:%s/server", g_jdklib, g_jdklib);
    SDL_snprintf(opt_errfile,   sizeof(opt_errfile), "-XX:ErrorFile=%s/hs_err_%%p.log", g_data_root);
    SDL_strlcpy(opt_heap,       "-Xmx1g", sizeof(opt_heap));

    /* 禁用 ARM SVE：否则 JVM 在 JNI_CreateJavaVM 期间 SIGILL 崩溃。
     * 必须先解锁诊断选项。 */
    SDL_strlcpy(opt_unsve,  "-XX:+UnlockDiagnosticVMOptions", sizeof(opt_unsve));
    SDL_strlcpy(opt_sve,    "-XX:UseSVE=0", sizeof(opt_sve));

    /* os.name 必须是 Linux：LWJGL 每次 native 查找都依据它，
     * 真实值会让游戏去找不存在的 HarmonyOS natives。 */
    SDL_strlcpy(opt_osname,   "-Dos.name=Linux", sizeof(opt_osname));

    /* user.home 由 ArkTS 算好传进来：不隔离 = 数据根本身，隔离 = <根>/instances/<键>/sets/default。
     * resolve_user_home 只做校验与建目录，不做决策。 */
    {
        char home[PLAN_USERHOME_CAP];
        resolve_user_home(home, sizeof(home));
        SDL_snprintf(opt_userhome, sizeof(opt_userhome), "-Duser.home=%s", home);
    }

    /* user.dir 不随隔离走，是进程工作目录。 */
    SDL_snprintf(opt_userdir,  sizeof(opt_userdir),  "-Duser.dir=%s",  g_data_root);

    /* 操作方案：Unciv 用 Gdx.app.getType() 决定输入层与 UI 缩放，而 Sdl3Application
     * 的类型必须在构造时定好。HarmonyLauncher 读这个属性来选 ApplicationType。 */
    SDL_snprintf(opt_mobile, sizeof(opt_mobile), "-Dunciv.mobile=%s",
                 read_game_ui_mode() ? "true" : "false");

    /* 游戏语言：ArkTS 已从游戏认得的那 35 个 locale ID 里选过，这里只校验形状。 */
    char opt_language[64];
    char opt_country[64];
    resolve_game_locale(opt_language, sizeof(opt_language),
                        opt_country,  sizeof(opt_country));

    /* mods 目录：Unciv 默认把 mods 放在自己的本地存储里，那是本应用沙箱 ——
     * 玩家放不了文件的地方。ArkTS 给了玩家可见的目录就指过去，没给就不设这个属性
     * （传空字符串会让回退失效，不设更好）。 */
    if (g_plan.mods_dir[0] != '\0') {
        SDL_snprintf(opt_modsdir, sizeof(opt_modsdir), "-Dunciv.modsDir=%s", g_plan.mods_dir);
        SDL_Log(" mods will be loaded from: %s", g_plan.mods_dir);
    } else {
        opt_modsdir[0] = '\0';
        SDL_Log(" no mods dir in the plan -- Unciv will use its own local storage");
    }

    JavaVMOption options[BASE_OPTS + MAX_EXTRA_OPTS];
    options[0].optionString = opt_classpath;  options[0].extraInfo = NULL;
    options[1].optionString = opt_home;       options[1].extraInfo = NULL;
    options[2].optionString = opt_tmpdir;     options[2].extraInfo = NULL;
    options[3].optionString = opt_libpath;    options[3].extraInfo = NULL;
    options[4].optionString = opt_encoding;   options[4].extraInfo = NULL;
    options[5].optionString = opt_headless;   options[5].extraInfo = NULL;
    options[6].optionString = opt_bootlib;    options[6].extraInfo = NULL;
    options[7].optionString = opt_errfile;    options[7].extraInfo = NULL;
    options[8].optionString = opt_heap;       options[8].extraInfo = NULL;
    options[9].optionString = opt_unsve;      options[9].extraInfo = NULL;
    options[10].optionString = opt_sve;       options[10].extraInfo = NULL;
    options[11].optionString = opt_osname;    options[11].extraInfo = NULL;
    options[12].optionString = opt_userhome;  options[12].extraInfo = NULL;
    options[13].optionString = opt_userdir;   options[13].extraInfo = NULL;
    options[14].optionString = opt_lwjglpath; options[14].extraInfo = NULL;
    options[15].optionString = opt_mobile;    options[15].extraInfo = NULL;
    options[16].optionString = (opt_modsdir[0] != '\0') ? opt_modsdir : NULL;
    options[16].extraInfo = NULL;
    /* 语言追加在末尾（17、18），不改变前面的下标，最小模式因此不会错位。 */
    options[17].optionString = (opt_language[0] != '\0') ? opt_language : NULL;
    options[17].extraInfo = NULL;
    options[18].optionString = (opt_country[0] != '\0') ? opt_country : NULL;
    options[18].extraInfo = NULL;

    /* 本平台没有 glX 也没有 wgl：LWJGL 的 GL 静态块会依次找 libGLX/libGL/libEGL.so.1，
     * 全部落空后抛 "There is no OpenGL context management API available"。
     * Sdl3Application 随后用 SDL_GL_GetProcAddress 显式喂它，所以关掉自动探测。 */
    SDL_strlcpy(opt_glexplicit, "-Dorg.lwjgl.opengl.explicitInit=true", sizeof(opt_glexplicit));
    options[19].optionString = opt_glexplicit; options[19].extraInfo = NULL;

    /* natives 都是本地交叉编译的，SHA1 永远对不上上游 natives jar 里的记录。 */
    SDL_strlcpy(opt_nohash, "-Dorg.lwjgl.util.NoHashChecks=true", sizeof(opt_nohash));
    options[20].optionString = opt_nohash;     options[20].extraInfo = NULL;

    /* 追加项来自 ArkTS 传进来的 plan，排在 BASE_OPTS 之后。 */
    const int nExtra = g_plan.extra_count;
    for (int i = 0; i < nExtra; i++) {
        options[BASE_OPTS + i].optionString = g_plan.extra_opts[i];
        options[BASE_OPTS + i].extraInfo = NULL;
    }

    int nOpts;
    if (g_plan.dev_minimal) {
        SDL_Log(" ** MINIMAL option set requested: classpath/tmpdir/Xmx only **");
        JavaVMOption kept[3 + MAX_EXTRA_OPTS];
        kept[0] = options[0];
        kept[1] = options[2];
        kept[2] = options[8];
        for (int i = 0; i < nExtra; i++) kept[3 + i] = options[BASE_OPTS + i];
        nOpts = 3 + nExtra;
        for (int i = 0; i < nOpts; i++) options[i] = kept[i];
    } else {
        nOpts = BASE_OPTS + nExtra;
    }

    /* 可执行内存不可用时强制 -Xint。判决来自 features/execenv 的启动前探测
     * （execmem 是闸门），这里只执行，不自己测。dev_noexec 表示忽略探测结果。 */
    const bool incapable = g_plan.dev_noexec || !g_plan.exec_mem_ok;
    if (incapable) {
        int already = 0;
        for (int i = 0; i < nOpts; i++) {
            if (options[i].optionString != NULL
                && SDL_strcmp(options[i].optionString, "-Xint") == 0) {
                already = 1;
                break;
            }
        }
        if (already) {
            SDL_Log(" executable memory unavailable and -Xint is already set");
        } else if (nOpts < BASE_OPTS + MAX_EXTRA_OPTS) {
            static char forced_xint[] = "-Xint";
            options[nOpts++].optionString = forced_xint;
            SDL_Log(" !! executable memory unavailable -- FORCING -Xint");
        } else {
            SDL_Log(" !! executable memory unavailable and NO ROOM to add -Xint");
        }
    } else {
        SDL_Log(" executable memory works -- JIT kept");
    }
    if (g_plan.dev_noexec) {
        SDL_Log(" NOTE: dev_noexec was set, the probe result is ignored");
    }

    /* 丢掉 NULL 选项，保持计数准确。 */
    {
        int kept = 0;
        for (int i = 0; i < nOpts; i++) {
            if (options[i].optionString != NULL) options[kept++] = options[i];
        }
        if (kept != nOpts) SDL_Log(" %d option(s) left unset and not passed", nOpts - kept);
        nOpts = kept;
    }

    JavaVMInitArgs args;
    SDL_memset(&args, 0, sizeof(args));
    args.version = JNI_VERSION_1_8;
    args.nOptions = nOpts;
    args.options = options;

    /* 先严格模式，让 JVM 明确报告未知选项；不成功再宽松，保证一个坏 flag 不会让启动器挂掉。 */
    args.ignoreUnrecognized = JNI_FALSE;

    SDL_Log(" calling JNI_CreateJavaVM (strict) ...");
    for (int i = 0; i < args.nOptions; i++) SDL_Log("   opt: %s", options[i].optionString);

    JavaVM *vm = NULL;
    JNIEnv *env = NULL;
    jint rc = create(&vm, (void **)&env, &args);
    SDL_Log(" JNI_CreateJavaVM (strict) returned %d", (int)rc);

    if (rc != JNI_OK && nOpts > BASE_OPTS) {
        SDL_Log(" !! strict mode refused the options; extras were:");
        for (int i = BASE_OPTS; i < nOpts; i++) SDL_Log("      %s", options[i].optionString);
        SDL_Log("    retrying lenient ...");
        args.ignoreUnrecognized = JNI_TRUE;
        rc = create(&vm, (void **)&env, &args);
        SDL_Log(" JNI_CreateJavaVM (lenient) returned %d", (int)rc);
    }

    if (rc != JNI_OK || !env) {
        SDL_Log(" !! JVM creation failed (rc=%d)", (int)rc);
        return 6;
    }

    /*  立刻置 stage。JNI_CreateJavaVM 是唯一一种「失败时进程当场停死、什么都不留下」
     * 的调用（没有日志行、没有 faultlog、没有返回码）。ArkTS 看到 stage 仍是 NONE
     * 而进程没了，就是它发生过 —— 这是唯一能识别那种失败的办法。 */
    atomic_store(&g_plan.stage, PLAN_STAGE_JVM);
    SDL_Log(" *** JVM CREATED *** vm=%p env=%p", (void *)vm, (void *)env);

    /* 从 native 调 System.out.println，验证 JVM 基本可用。 */
    jclass syscls = (*env)->FindClass(env, "java/lang/System");
    jfieldID outId = (*env)->GetStaticFieldID(env, syscls, "out", "Ljava/io/PrintStream;");
    jobject out = (*env)->GetStaticObjectField(env, syscls, outId);
    jclass pscls = (*env)->FindClass(env, "java/io/PrintStream");
    jmethodID println = (*env)->GetMethodID(env, pscls, "println", "(Ljava/lang/String;)V");
    (*env)->CallVoidMethod(env, out, println,
        (*env)->NewStringUTF(env, "*** HELLO FROM THE JVM ***"));

    /* 取 VM 内部指标：当前时间、可用核数、最大堆（验证 -Xmx 是否真的生效）。 */
    jmethodID curTime = (*env)->GetStaticMethodID(env, syscls, "currentTimeMillis", "()J");
    jlong ms = (*env)->CallStaticLongMethod(env, syscls, curTime);
    jclass rtcls = (*env)->FindClass(env, "java/lang/Runtime");
    jmethodID getRt = (*env)->GetStaticMethodID(env, rtcls, "getRuntime", "()Ljava/lang/Runtime;");
    jobject rt = (*env)->CallStaticObjectMethod(env, rtcls, getRt);
    jmethodID avail = (*env)->GetMethodID(env, rtcls, "availableProcessors", "()I");
    jint cpus = (*env)->CallIntMethod(env, rt, avail);
    jmethodID maxmem = (*env)->GetMethodID(env, rtcls, "maxMemory", "()J");
    jlong maxheap = (*env)->CallLongMethod(env, rt, maxmem);

    SDL_Log(" currentTimeMillis = %lld", (long long)ms);
    SDL_Log(" availableProcessors = %d", (int)cpus);
    SDL_Log(" runtime maxMemory = %lld bytes (%.0f MB)  <- reflects -Xmx",
            (long long)maxheap, (double)maxheap / (1024.0 * 1024.0));
    SDL_Log(" *** JAVA IS RUNNING ON HARMONYOS ***");

    if ((*env)->ExceptionCheck(env)) {
        SDL_Log(" !! a Java exception is pending");
        (*env)->ExceptionDescribe(env);
        (*env)->ExceptionClear(env);
    }

    /* 以上检查是 JVM 健康的廉价验证，通过后才启动游戏。
     * dev_nogame 可跳过启动，便于单独回归「JVM 起得来」这一步。 */
    if (g_plan.dev_nogame) {
        SDL_Log(" ** dev_nogame requested: stopping before the game is launched **");
        return 0;
    }

    preload_unciv_natives(env);
    configure_game_sdl();

    /* 原样透传 launch_game 的返回码 —— 它非零意味着「这个 jar 起不来游戏」，
     * 与 0 是两件事，不能被吞掉。 */
    return launch_game(env);
}
