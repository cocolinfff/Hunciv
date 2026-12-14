//
// 启动前的一次性探测：匿名 RWX 页能不能 mmap 出来。
//
// 为什么必须探：HotSpot 的 JIT 要这种页。坚盾模式（未授予
// ALLOW_WRITABLE_CODE_MEMORY）下 mmap 带 PROT_EXEC 当场 EPERM，而 JVM 不是在这里
// 报错，是稍后死在 SIGILL 上 —— 不留日志、不留 faultlog、不留返回码。
// 探不到就让 jvm.c 强制 -Xint，游戏慢但能跑。
//
// 为什么在 native 而不在 ArkTS：ArkTS 没有 mmap。判决经 LaunchPlan.execMemOk 传回去，
// 与 globals.h 里「输入：ArkTS 写，native 只读」的分工一致。
//

#include <napi/native_api.h>
#include <sys/mman.h>
#include <unistd.h>
#include "globals.h"

napi_value probe_exec_memory(napi_env env, napi_callback_info info)
{
    (void) info;

    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) {
        page = 4096;
    }

    void *p = mmap(NULL, (size_t) page, PROT_READ | PROT_WRITE | PROT_EXEC,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    bool ok = (p != MAP_FAILED);
    if (ok) {
        munmap(p, (size_t) page);
    }

    SDL_Log(" exec-memory probe: %s",
            ok ? "anonymous RWX available -- JIT kept"
               : "refused -- the JVM will be forced to -Xint");

    napi_value result;
    napi_get_boolean(env, ok, &result);
    return result;
}