# Hunciv

把 [Unciv](https://github.com/yairm210/Unciv) 搬到 HarmonyOS PC（2in1 / 平板）上跑起来。

Unciv 是 libgdx 写的 JVM 游戏，官方没有鸿蒙后端。这里不改游戏逻辑 ——
**`unciv/core/` 零改动**，`git diff core/` 为空是验收项。补的是它下面缺的三层：
一个能在鸿蒙上起 HotSpot 的引导层、一个 SDL3 的 libgdx 后端、一个实现 core 既有平台接口的
harmonyos 模块。

## 状态

真机可玩。验证设备：MateBook Pro S（MOR-M1，API 26，arm64-v8a，3120×2080）。

未完成的是验收基线：200+ 回合稳定性、存读档、mod 安装、退出无 Cpp Crash。

**已知缺口**：文本输入。同一进程里有两份 `libSDL3.so` 映射，`napi_ref` 属于各自的
`napi_env`，IME 桥不过去。目前由 `SDL_OpenHarmonyDispatchKeyEvent` 合成按键代替，
中文输入不可用。

## 三层

| 层 | 位置 | 许可 | 干什么 |
|---|---|---|---|
| 引导层 | `runtime/cpp/` + `host/`（ArkTS） | GPL-2.0-only | 起 JVM、接管 XComponent、崩溃现场、退出握手 |
| 后端层 | `gdx-backend-sdl3/` | Apache-2.0 | 窗口 / 输入 / GLES 上下文 / OpenAL，替掉 lwjgl3 后端 |
| 游戏层 | `patches/unciv-harmonyos.patch` | MPL-2.0 | 字体、日志、存读档、显示、音频，实现 core 的既有接口 |

许可分层与**一处已知的 GPL-2.0-only / Apache-2.0 不兼容**见 [NOTICE.md](NOTICE.md)。
仓库整体按 GPL-2.0-only 发布，但这不是一句「已经合规」的声明，请先读那一节。

## 仓库布局

```
runtime/cpp/          引导层 C 源码（libmain.so）
runtime/sdl-patches/  SDL 补丁：三个编译修复 + 一个输入日志开关
gdx-backend-sdl3/     libgdx 后端，Gradle 模块
host/                 ArkTS 宿主工程（GameAbility / XComponent / 失败面板）
patches/              注入 Unciv 的补丁：harmonyos 模块 + 两个 gradle 改动
scripts/              全部构建与上机脚本
unciv.lock.json       Unciv 版本与关键依赖指纹，唯一的事实来源
.github/workflows/    CI：Linux 验 jar，Windows 出 HAP，打 tag 发 Release
docs/VERSIONS.md      工具链版本、与交付计划的偏差、包体组成、签名坑
runtime/DEVICE_TEST.md 真机验证清单：三条证据通道、阶段判读、退出码
unciv/                submodule，钉在 unciv.lock.json 指定的上游版本
third_party/MindustryArkCore/  submodule，SDL 鸿蒙后端的来源
```

`sdk/`、`downloads/`、`build/`、`third_party/SDL/` 不在版本控制里 —— 体积以 GB 计，
且华为 SDK 不可再分发。`fetch_deps.py` 按固定版本和 SHA-256 取得它们，结果不进仓库。

## 构建

需要 Python 3.11+（用到 `tomllib`）、Node.js 和 Git。SDK、JDK 与源码快照都由脚本下载，
版本钉在脚本里，取得方式见 [docs/VERSIONS.md](docs/VERSIONS.md)。

```bash
git submodule update --init --recursive
py -3 scripts/fetch_deps.py          # SDK、宿主 JDK、SDL/OpenAL/libgdx 源码、LWJGL natives
py -3 scripts/build_all.py           # 本地预处理 + 游戏 jar + 未签名 HAP
```

之后每次出包：

```bash
py -3 scripts/build_all.py --skip-deps
```

常用开关：`--verify-only` 只做 sync + jar + 校验（CI 的 Linux 任务）；`--skip-native`
复用 `build/` 下的原生库；`--clean` 重建并清 HAP 缓存；`--npm-install` 先装 hvigor。

`build_all.py` 先跑 `sync_unciv.py`：它把 `unciv/` 切到锁里的 commit 并注入补丁。
补丁只认「工作树脏得正好等于这个补丁」的情况，别的手改会直接报错，不会覆盖。
`-Pharmonyos` 不能省（脚本已经代劳）：harmonyos 与 gdx-backend-sdl3 只在它存在时被 include。

产物是 `host/entry/build/default/outputs/default/entry-default-unsigned.hap`，
约 100 MiB，组成与「为什么曾经是 210 MB」见 [docs/VERSIONS.md](docs/VERSIONS.md)。

### 换 Unciv 版本

`unciv.lock.json` 钉版本、commit 和关键依赖的版本。上游发小版本且依赖没动时，
只需一条命令：

```bash
py -3 scripts/update_unciv.py --version 5.0.5   # 或 --latest
py -3 scripts/build_all.py --verify-only        # 先验 jar，再出包
```

若有关键依赖变化（AGP / Kotlin / coroutines / gdx / ktor / jna / logback / clikt /
purity / Gradle），工具会打印新旧版本并**还原到原版本后以 1 退出**，锁不会被改写。
确认兼容后重跑并加 `--allow-dep-change`。CI 里的
[update-unciv 工作流](.github/workflows/update-unciv.yml) 也是这套流程：
跑通后自动开 PR，依赖有变就直接失败、等人处理。

### CI 与发布

`.github/workflows/build.yml` 分三段：Linux 上跑 `--verify-only`（每次 push / PR），
Windows 上跑完整出包（main 与 tag），`v*` tag 再把未签名 HAP 和 SHA-256 发成 Release。
签名密钥不在 CI 里 —— 安装前用 `scripts/sign_hap.py` 或 DevEco 自己签。

发布只需要推 main、打 tag（例如 `v5.0.4-hunciv.1`），不需要任何 secret：
CI 用 GITHUB_TOKEN 建 Release。仓库里不含 SDK、JDK、构建产物或签名材料，
克隆大小保持在源码量级。

### 上机与排查

```bash
py -3 scripts/sign_hap.py           # 用 SDK 自带密钥签，不需要 DevEco
py -3 scripts/run_device.py install
py -3 scripts/run_device.py launch

py -3 scripts/run_device.py info    # 形态 / API / ABI / UDID
py -3 scripts/run_device.py logs    # 另开终端挂着
py -3 scripts/run_device.py pull    # 取回 stdout / stderr / crash 现场

# 排障时加 --devlog：hilog 镜像全程保持 INFO，并逐条打印输入事件。
# 缺省下游戏接管画面后只镜像 WARN 以上 —— 稳态 INFO 只落 stderr.log；
# 启动与失败路径仍然全量，排查启动问题不必带开关。
py -3 scripts/run_device.py launch --devlog
```

这个移植最难的失败恰好是**不留日志**的那种（HotSpot 在 `JNI_CreateJavaVM` 内部
`vm_exit_during_initialization`，进程当场停死）。三条证据通道、阶段判读与退出码对照
见 [runtime/DEVICE_TEST.md](runtime/DEVICE_TEST.md)。

## 几个绕不过去的坑

细节都在源码注释和 docs 里，这里只列标题，省得后来人再踩一遍：

- **ARM SVE**：不关就在 `JNI_CreateJavaVM` 期间 SIGILL。要
  `-XX:+UnlockDiagnosticVMOptions -XX:UseSVE=0`。
- **可执行内存**：只有 HAP 的 lib 区可执行，沙箱 noexec。启动前探测匿名 RWX 页，
  拿不到就强制 `-Xint`。权限要进签名 profile 的 `acls`，光在 `module.json5` 声明会被拒装。
- **java.home 必须原样住在 bundle 里**：HotSpot 从 libjvm 自己的加载路径推 java.home 并
  stat `lib/modules`，早于 `-D` 解析。hvigor 默认只收 `*.so`，要
  `nativeLib.collectAllLibs: true`。
- **libSDL3.so 双映射**：ArkTS 与游戏经不同 linker namespace 各映射一份，C 静态变量不互通。
  三个固定槽位传 component / surface / window，回调由持有窗口的那份接管。
- **不要从 JNI 调 `System.load`**：它 `@CallerSensitive`，没有调用者栈帧时库会落在
  bootstrap loader 上，游戏的类看不见符号。改由 Java 侧的 `NativeLoader` 加载。
- **不要从 SDL_main 返回**：置原子标志 → terminateSelf → ackExit → `_exit`。
  直接 `_exit` 会被系统归档成 Cpp Crash。
- **gdx natives 的 body 直接拿参数当指针**：除 Gdx2DPixmap 自己调
  `GetDirectBufferAddress` 外，BufferUtils / Matrix4 / ETC1 / FreeType 都要先编组。
  重载只能导出签名长名。

## 许可

仓库整体 GPL-2.0-only，全文见 [LICENSE](LICENSE)。
各层来源、改了什么、随包分发的运行时许可，以及那处已知的不兼容，见 [NOTICE.md](NOTICE.md)。