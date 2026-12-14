# 工具链与 SDK 版本清单

记下实际用了什么、从哪来、以及和交付计划的偏差。所有条目都在本机验证过。

## 已落地

| 组件 | 版本 | 来源 |
|---|---|---|
| OpenHarmony SDK | 6.1.0.47（apiVersion 23，Release） | `downloads/ohos-sdk-6.1.1-LTS.tar.gz`，内含 windows/linux 两套组件 zip |
| SDK 组件 | ets / js / native / previewer / toolchains | 同上，五个都解了 —— 少一个 hvigor 报 `SDK component missing` |
| hvigor | 6.26.22 | `https://repo.harmonyos.com/npm/`（华为云 npm 镜像没有 `@ohos/hvigor`） |
| hvigor-ohos-plugin | 6.26.22 | 同上 |
| 宿主 JDK（Windows） | Temurin 21.0.13.1+2 LTS | `downloads/temurin21-win-x64.zip`，编游戏 jar，也供 hvigor 的 PackageHap 用 |
| 设备 JDK | OpenJDK 21.0.10_p7-r0，Alpine aarch64 musl，jlink 裁剪至 9 模块 | `downloads/jdk-musl/openjdk21-jmods-*.apk` → `build_jdk_image.py` → `prep_jdk.py` 改写 DT_NEEDED |
| SDL3 | commit `212ad6b9785c0380e7fe66293a62772e9143a8af`（自报 3.5.0） | `downloads/sdl-main.tar.gz`，`CMakeLists.txt` 的 git blob 作哨兵；六文件覆盖 + 四个本地补丁 |
| libgdx | 1.14.2 | `downloads/libgdx` 稀疏检出 |
| FreeType | 2.13.3（submodule 42608f77） | 同上 |
| OpenAL-soft | 1.24.3 | `downloads/openal-soft-1.24.3.tar.gz` |
| LWJGL | 3.4.3 | `downloads/m2` |

## 与交付计划的偏差

**一、API 23，不是 24/26。** 计划要求 `compatibleSdkVersion 6.1.1(24)` /
`targetSdkVersion 26.0.0`。公开的 6.1.1 LTS 包里装的是 6.1.0.47 组件，自报
apiVersion 23，声明文件里也搜不到 `@since 24`。hvigor 6.26.22 的版本映射确认
`6.1.0 → 23`、`6.1.1 → 24`，即 24 需要另一份组件，公开渠道没有。

**二、OpenHarmony SDK，不是 HarmonyOS SDK。** 组件描述文件是 `oh-uni-package.json`
（OpenHarmony 格式），HarmonyOS 那套要 `sdk-pkg.json`。所以工程声明
`runtimeOS: "OpenHarmony"` + 整数 `compileSdkVersion/compatibleSdkVersion: 23`。
正式对 HarmonyOS 发版需要 DevEco Studio 内置的那份 SDK，届时改回
`"6.1.0(23)"` / `runtimeOS: "HarmonyOS"`。

**三、SDK 目录必须按 API 版本分层。** hvigor 只认 `sdk/ohos/23/<组件>`；平铺
`sdk/ohos/<组件>` 会被判成「SDK management mode has changed」并拒绝构建。

**四、modelVersion 是 hvigor 项目模型版本，与 SDK 版本无关。** 取 `6.0.1`，
`hvigor-config.json5` 与 `oh-package.json5` 两处必须一致。

**五、公开 SDK 里没有 ohpm。** 两个 NAPI 类型包（`libmain.so`、`libSDL3.so`）由
`scripts/build_hap.py` 手工摆进 `entry/oh_modules/`，等价于 `ohpm install` 的结果。

## 模拟器：当前不可用

- 公开 SDK 包里没有 emulator / system-image 组件，只有上表五个。
- DevEco 的模拟器要经 IDE 下载，且需要**已实名认证的华为账号**。
- **Windows 上的模拟器是 x86_64**，本工程的 HAP 只有 arm64-v8a。只带 arm64 so 的包
  装到 x86_64 模拟器会报 9568347（解析 so 失败）。macOS(Apple Silicon) 的模拟器才是
  arm64-v8a。

要在 Windows 模拟器上跑，需要补一整条 x86_64 切片：Alpine 有 x86_64 的
openjdk21 musl 包（`prep_jdk.py` 的改写手法同样适用），LWJGL 换 natives-linux-x64，
OpenAL / gdx natives / SDL3 / 引导层按 `--target=x86_64-linux-ohos` 重编。
工作量不小，且模拟器本身仍需账号才能下载。

## 一键构建

上表所有外部输入都由 `scripts/fetch_deps.py` 按固定版本与 SHA-256 取得，落在
`sdk/` 与 `downloads/`（均 gitignored）。首次：

```
py -3 scripts/fetch_deps.py
py -3 scripts/build_all.py
```

之后每次出包：

```
py -3 scripts/build_all.py --skip-deps
```

`build_all.py` 的顺序就是下面的依赖顺序：fetch_sources → 引导层/SDL3 → jlink JDK →
LWJGL natives → OpenAL → gdx natives → 游戏 jar → jar 校验 → HAP。
`--verify-only` 只跑 sync、jar 与校验，CI 的 Linux 任务用它。

产物 `entry-default-unsigned.hap`，**100 MiB**。组成：

| 部分 | 大小 |
| --- | --- |
| 游戏 fat jar | 45.9 MB |
| JDK（9 个模块的 jlink 镜像 + HotSpot + natives） | 46.6 MB |
| libSDL3.so | 5.3 MB |
| gdx / OpenAL / LWJGL / libc++_shared | 6.2 MB |
| 引导层 libmain.so + 锚库 libjvm.so | 0.2 MB |

### 为什么曾经是 210 MB

早先直接搬 Alpine 的 `openjdk21-jre` 整包：**69 个模块**，光 `lib/modules` 就 142.6 MB，
其中 `jdk.localedata` 29 MB、`jdk.compiler` 8 MB，还有 `jdk.javadoc`/`jshell`/`jpackage`
这些运行时根本用不到的开发工具。

`build_jdk_image.py` 改用 jlink 只取需要的模块。模块集由 `jdeps --print-module-deps`
对游戏 jar 算出，再加一个 jdeps 看不见的：

- **`jdk.charsets` 必须手工加。** `kotlin.text.Charsets` 是 object，初始化时
  `Charset.forName("ISO-8859-1")`，而任何用到 `Charsets.UTF_8` 的代码都会触发它。
  缺了就是 `ExceptionInInitializerError`，游戏一行画面都画不出来。字符串查找对字节码
  分析不可见 —— 这类缺口只能靠人补。
- `java.desktop` 留着，因为 core/ 用了 `java.awt.Rectangle`（窗口边界）和 `Label.CENTER`，
  而 core/ 不许改。那里是纯 Java，prep_jdk 不搬任何 AWT 成像 native。

jlink 在宿主上跑、产出目标平台的镜像：`--module-path` 指向 aarch64 的 jmods 就够了。
jmods 取自 Alpine `openjdk21-jmods` APK（v3.21，与原 JDK 同一构建）。两处 jlink 不管的：
原生符号表要自己 `llvm-strip --strip-all`（`--strip-debug` 只动 Java 调试属性，
libjvm.so 会停在 23 MB 而不是 18 MB）；产物仍是 musl 链接，交给 prep_jdk 改 SONAME。

顺带修好一个旧 payload 的隐患：Alpine 那份**没有 `cacerts`**，HTTPS 会没有信任库。
jlink 生成的镜像自带，现在包里有 132 KB 的 `jdk/lib/security/cacerts`。

## java.home 必须原样住在 bundle 里

HotSpot 在 `os::init_system_properties_values()` 里从 **libjvm 自己的加载路径**剥三层
分量推出 java.home，紧接着 `stat <java.home>/lib/modules`，失败就
`vm_exit_during_initialization("Failed setting boot class path.")`。这一切都在
`JNI_CreateJavaVM` 内部、`-Djava.home` 被解析**之前**，而 `os::jvm_path()` 还会对
dladdr 的结果做 `realpath` —— 所以传属性、做符号链接都救不回来。

结论：模块镜像必须叫 `modules`，且必须真的在 bundle 的 `jdk/lib/` 下。
hvigor 默认只收 `**/*.so*`（`NativeConst.LIBRARY_FILE_PATTERN`），
`build-profile.json5` 里 `buildOption.nativeLib.collectAllLibs: true` 把它换成 `**/*`。
有了这个开关，整棵 java.home（`modules`、`tzdb.dat`、`jrt-fs.jar`、`release`、
`conf/`、`lib/security/`）都用真名分发，**运行期一个字节都不搬**。
早先那套「加 `.so` 后缀进包、启动时拷进沙箱再改回真名」的做法因此整套删除：
它既慢（首启要搬 27 MB），又根本赶不上 HotSpot 取 boot class path 的时机。
游戏 jar 仍叫 `unciv.jar.so` —— 那个名字只有我们自己读，JVM 按给定名字开 classpath
条目、只验 `PK` 魔数，后缀无所谓。

## 分体式的边界

只有 HAP 的 lib 区可执行，沙箱 filesDir 是 noexec。所以：

- **游戏 jar 可以外置**：`resolve_game_jar()` 接受任意绝对路径，jar 是 JVM 当 zip 读的数据，
  不需要执行权限；`want.parameters['gameJar']` 已能覆盖。
- **运行时不能后装**：JDK / libSDL3 / libgdx / libopenal 都要 dlopen。
- **HNP 不是后装通道**。查过了：`hnpcli` 只是**构建期打包**工具（`pack`，没有 `install`），
  `.hnp` 要放进工程的 `hnp/<abi>/` 并在 `module.json5` 声明 `hnpPackages`，随 HAP 一起签名安装。
  设备端的 `hnp install` 要开发者模式 + shell，普通应用调不到；`INSTALL_BUNDLE` 是 system_core。
  华为官方口径是 HNP 无移动端场景、PC 上属非正式支持、不建议应用直接用。
  它能替掉 `.so` 后缀伪装那套 hack，但换不来按需下载，且未实机验证，故本工程不用。
- **mod 是数据，能外置**，但 jvm.c 设的 `-Dunciv.modsDir` 目前**游戏侧无人读取**，
  core/ 走 `UncivFiles.getModsFolder()`（从 user.home 推）。要生效得走 `userHome`，
  或在我们自己的 harmonyos 模块里重定向。

## 版本锁定与 CI

`unciv.lock.json` 是 Unciv 版本的唯一事实来源：tag、完整 commit、补丁路径，以及
`libs.versions.toml` 里十个关键版本（AGP / Kotlin / coroutines / gdx / ktor / jna /
logback / clikt / purity + Gradle wrapper）。submodule 的 gitlink 只是缓存。

- `sync_unciv.py`：把 `unciv/` 切到锁上的 commit 并注入补丁。工作树脏但不再等于
  该补丁时直接报错，不会覆盖手改；`harmonyos/build` 下的产物会被忽略。
- `update_unciv.py --version X` / `--latest`：换版本并改写锁；关键依赖有变化时
  打印差异、还原原版本、以 1 退出，确认兼容后加 `--allow-dep-change` 重跑。
- CI 每次先跑 sync，所以 clone 到的 gitlink 落后于锁也能构建出锁里的版本。

`.github/workflows/build.yml`：Ubuntu 跑 `--verify-only`；Windows 跑完整 HAP
（main / tag）；`v*` tag 发未签名 HAP 与 SHA-256。`.github/workflows/update-unciv.yml`
是手触发的换版本 PR。CI 缓存 `sdk/ohos/23`、宿主 JDK、payload、原生 `build/` 与
Gradle；不缓存 3.1 GB 的 SDK 压缩包（`fetch_deps.py --prune` 装完即删）。

## 签名

`scripts/sign_hap.py` 可用可不用。它不需要 DevEco：`sdk/ohos/23/toolchains/lib` 自带
`OpenHarmony.p12`（八个社区 alias，口令 `123456`）、profile 证书链和未签名模板，
配 `hap-sign-tool.jar` 就能签，且会验签。三处坑：

- `sign-app` 的 `-appCertFile` 要**证书链**且**根在前**，只给叶子证书报 11013004。
- keystore 里 `openharmony application release` 存的那张叶子是**自签的**；真正 CA 签发的
  那张在 profile 模板的 `development-certificate` 字段里，是同一对密钥。
- `ALLOW_WRITABLE_CODE_MEMORY` 是 `system_basic` 而应用是 normal APL，必须进 profile 的
  `acls.allowed-acls`，光在 `module.json5` 里声明会被拒装。

**无论用谁签，profile 的 `acls` 都必须带上那个权限**，否则 JIT 拿不到 RWX 页，
bootstrap 强制 `-Xint`，慢一个数量级。debug profile 还带 UDID 白名单，换设备要重签。

真机安装、启动、日志抓取与判读见 [runtime/DEVICE_TEST.md](../runtime/DEVICE_TEST.md)。