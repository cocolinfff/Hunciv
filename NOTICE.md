# 来源与许可

本移植把四种许可的代码放进同一个进程。下面逐层说明各层的来源、改了什么、以及边界在哪。
分发前请连同各上游许可全文一并阅读；本文件只是索引，不替代许可条款。

---

## 〇、本仓库的许可证，以及一处已知的不兼容

仓库整体按 **GPL-2.0-only** 发布（全文见 `LICENSE`）。这是被动选择：引导层派生自
MindustryArkCore，上游是 GPL-2.0-only，没有「或更高版本」的余地。各文件保留自己的
上游许可头，本仓库不对它们重新许可。

**已知不兼容**：`gdx-backend-sdl3/` 与 libgdx natives 是 Apache-2.0，而 Apache-2.0
与 GPL-2.0-only 不兼容 —— 它的专利授权与赔偿条款构成 GPL-2.0 第 6 节不允许的附加限制。
两者要到 GPL-3.0 才兼容，但引导层升不上去。

现状是：`libmain.so`（GPL-2.0-only）与 `Unciv-harmonyos.jar`（MPL-2.0 / Apache-2.0）
是两套独立编译产物，源码互不包含，只经 JNI 与 NAPI 的公开接口通信。它们是否构成
「同一作品」取决于分发方式与法律判断，**本仓库不作结论，也不声称已经合规**。

规避出口是明确的：替换引导层即可脱离 GPL-2.0-only。它只依赖 JNI 与 NAPI 的公开接口，
约 3,000 行 C，接口面在 `runtime/cpp/globals.h` 里写全了。换成自研实现后，整体可以走
Apache-2.0。需要严格合规的使用者应当自行评估，或者走这条路。

---

## 一、引导层 `runtime/cpp/` —— GPL-2.0-only

来源：MindustryArkCore（`third_party/MindustryArkCore`，GPL-2.0-only，全文见其 `LICENSE`）。

沿用的文件：

| 本仓库 | 上游对应 |
|---|---|
| `runtime/cpp/main.c` | `runtime/cpp/main.c` |
| `runtime/cpp/paths.c` | `runtime/cpp/paths.c` |
| `runtime/cpp/jvm.c` | `runtime/cpp/jvm.c` |
| `runtime/cpp/game.c` | `runtime/cpp/game.c` |
| `runtime/cpp/plan.c` | `runtime/cpp/plan.c` |
| `runtime/cpp/globals.h` | `runtime/cpp/globals.h` |
| `runtime/cpp/napi_init.c` | `runtime/cpp/napi_init.c` |
| `runtime/cpp/libjvm_anchor.c` | `runtime/cpp/libjvm_anchor.c` |
| `runtime/cpp/jni/jni.h`、`jni_md.h` | `third_party/jni/`（Oracle JNI 头，GPL-2.0-with-classpath-exception） |

本仓库新增、非上游衍生的文件：`bridge.c`（游戏线程 ↔ ArkTS 的文件选择桥）、
`execmem.c`（匿名 RWX 探测）、`jvm_soname_stub.c`（锚库 SONAME 桩）。

**边界**：引导层与游戏层是两套独立编译产物 —— `libmain.so` 与 `Unciv-harmonyos.jar`，
源码不互相包含，游戏逻辑一行未改。但两者运行在同一进程内，GPL 的传染性边界是否
成立取决于分发方式与法律判断，本文件不作结论。若需要规避，替换引导层实现即可：
它只依赖 JNI 与 NAPI 的公开接口。

## 二、SDL3 —— zlib，**修改版**

上游：`https://github.com/libsdl-org/SDL`，`main` 分支快照，固定 commit
`212ad6b9785c0380e7fe66293a62772e9143a8af`，树内自报版本 3.5.0。鸿蒙后端在
3.4.16 之后才合入 `main`，正式发行版里没有它。

**这不是原版 SDL3。** zlib 许可第 2 条要求修改版必须明确标注：

> Altered source versions must be plainly marked as such, and must not be
> misrepresented as being the original software.

重建方式：`py -3 scripts/fetch_sources.py`（上游快照 + 六文件覆盖 + 四个本地补丁）。
`downloads/sdl-main.tar.gz` 必须是该 commit 的包：脚本比对其 `CMakeLists.txt` 的 git
blob 与哨兵 `4f0b99c5…`，不是就拒绝使用，不会悄悄换成另一棵树。

### 改动清单

第一层，来自 MindustryArkCore 的六个文件（合计 3,033 行，全部位于鸿蒙后端目录）：

| 文件 | 行数 | 改了什么 |
|---|---:|---|
| `src/core/openharmony/SDL_openharmony.c` | 1,324 | 输入法（IME）事件通道 |
| `src/video/openharmony/SDL_openharmonyevents.c` | 930 | 双映射桥 + XComponent 回调接管 |
| `src/video/openharmony/SDL_openharmonyevents.h` | 52 | 双映射桥声明 |
| `src/video/openharmony/SDL_openharmonyvideo.c` | 447 | 双映射桥 |
| `src/video/openharmony/SDL_openharmonyvideo.h` | 67 | `SDL_OPENHARMONY_BRIDGE_*` 槽位定义 |
| `src/video/openharmony/SDL_openharmonywindow.c` | 213 | `SDL_OpenHarmonyAdoptXComponent` |

为什么必须改：同一进程里有两份 `libSDL3.so` 映射（ArkTS 的 XComponent 一份，游戏侧一份），
C 静态变量在两份之间不互通。三个固定槽位把 `component` / `surface` / `window` 从一份
映射传到另一份；回调必须由持有窗口与事件队列的那一份接管，否则触摸事件解引用空指针。

第二层，本仓库的四个补丁（`runtime/sdl-patches/`）。前三个少了这棵树编译不过；第四个改的是行为，不装也能跑，但输入热路径会多出逐事件的日志 I/O：

| 补丁 | 文件 | 修了什么 |
|---|---|---|
| `01-restore-cache-path.patch` | `SDL_openharmony.c` | 公布版删掉了 `SDL_GetOpenHarmonyInternalCachePath`，`SDL_sysfilesystem.c` 链接失败。恢复之，并把它与 `...InternalStoragePath` 收敛到一个 helper；helper 的缓存由调用方传入，两条路径各存各的（上游共用一个 static，谁先跑谁替另一个作答） |
| `02-native-window-pointers-c.patch` | `SDL_openharmonyvideo.c` | `SDL_OpenHarmonyGetNativeWindowPointers(void xcomponent, void window)` —— `void` 形参不是合法 C。函数体通过它们赋值、调用方传 `&voidxcomp`，故实为 `void**` 出参 |
| `03-native-window-pointers-h.patch` | `SDL_openharmonyvideo.h` | 同一处声明，与 02 配套 |
| `04-quiet-input-events.patch` | `SDL_openharmonyevents.c` | 逐事件的 TOUCH / TOUCH POINT / MOUSE 日志统一到默认关闭的运行时开关 `SDL_OHOS_LOG_INPUT`：每个指针事件一条日志就是一次无缓冲 stderr 写加一次 hilog 镜像，120 Hz 指针下每秒百条级。开关由启动器的 `devLog` 设定；触摸那两处原本是 `#if 0` 的死代码，现在接到同一个开关上 |

除上述六个文件外，`third_party/SDL` 与上游快照逐字节一致。

## 三、后端层 `gdx-backend-sdl3/` —— Apache-2.0

派生自 libgdx 的 `gdx-backend-lwjgl3`（Apache-2.0，文件头保留原版权声明）。
替换的是窗口/输入/GL 上下文的承载方式：LWJGL3 的 GLFW 回调模型换成 SDL3 的轮询模型，
GL 入口由 `SDL_GL_GetProcAddress` 提供。许可与上游一致。

## 四、游戏层 —— MPL-2.0

Unciv（`unciv/`，MPL-2.0）。**`core/` 零改动**，`git diff core/` 为空是验收项之一。
新增的只有 `unciv/harmonyos/` 一个模块，实现 core 已有的平台接口。

## 五、随包分发的运行时

| 组件 | 许可 | 位置 |
|---|---|---|
| OpenJDK 21（Eclipse Temurin） | GPL-2.0-with-classpath-exception | `sdk/jdk21-payload/` → HAP `libs/arm64-v8a/jdk/` |
| LWJGL 3 natives | BSD-3-Clause | `sdk/lwjgl-payload/` → HAP `lwjgl/` |
| OpenAL-soft 1.24.3 | LGPL-2.1（`COPYING`；`LICENSE-pffft` 另计） | `third_party/openal-soft-1.24.3/` → HAP `unciv/libopenal.so` |
| libgdx natives | Apache-2.0 | HAP `unciv/libgdx.so` |
| FreeType 2.13.3 | FTL 或 GPL-2.0 二选一（`docs/FTL.TXT`、`docs/GPLv2.TXT`），本移植选 FTL | HAP `unciv/libgdx-freetype.so` |

JDK 的 `java.home` 整棵以真名分发（HotSpot 从 libjvm 的加载路径推它）；只有游戏 jar
带 `.so` 后缀，因为 JVM 只按给定名字读 classpath 条目，后缀不参与解析。这是打包手法，
不构成对代码的修改。