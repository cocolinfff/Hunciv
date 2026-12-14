# 真机验证清单

arm64 真机路线。模拟器不可用的原因见 [docs/VERSIONS.md](../docs/VERSIONS.md)。

## 0. 前提

| 项 | 要求 | 怎么查 |
| --- | --- | --- |
| 设备形态 | `2in1` 或 `tablet` | `py -3 scripts/run_device.py info` |
| API | ≥ 14（`ALLOW_WRITABLE_CODE_MEMORY` 的 since） | 同上，看 `apiVersion` |
| ABI | 含 `arm64-v8a` | 同上，看 `abi` |
| 开发者模式 | 已开，USB 调试已授权 | `hdc list targets` 不能是 `[Empty]` |

`module.json5` 的 `deviceTypes` 只有 `2in1` 和 `tablet`，手机装不上。

**签名的信任根**：`scripts/sign_hap.py` 默认用 SDK 自带的 OpenHarmony 社区证书
（`toolchains/lib/OpenHarmony.p12`，口令 `123456`）。**商用 HarmonyOS 设备只认华为根**，
会拒绝这套签名。那种设备要走 AppGallery Connect 申请调试 profile，且 profile 的
`acls` 必须同样带上 `ohos.permission.kernel.ALLOW_WRITABLE_CODE_MEMORY`，然后：

```
py -3 scripts/sign_hap.py --profile <华为签发的.p7b> --keystore <你的.p12> ^
    --keystore-pwd <口令> --app-alias <别名> --app-cert <证书链.pem>
```

debug profile 里有 **UDID 白名单**，换设备必须重签。脚本默认自己 `hdc shell bm get --udid` 去取。

## 1. 一次完整流程

```
py -3 scripts/build_hap.py --clean          # 组装 payload + hvigor assembleHap
py -3 scripts/sign_hap.py                   # 生成 profile、签名、验签
py -3 scripts/run_device.py install
py -3 scripts/run_device.py logs            # 另开一个终端，先挂着
py -3 scripts/run_device.py launch
py -3 scripts/run_device.py pull            # 退出或崩溃之后
```

`build_hap.py --sign` 可以把前两步并成一条。

排查用的启动开关（都经 `want.parameters` 进 `GameAbility.buildPlan()`）：

- `launch --nogame` —— JVM 起来就停，不进游戏。用来把「JVM 的问题」和「游戏的问题」分开。
- `launch --noexec` —— 无视 RWX 探测结果，强制 `-Xint`。用来确认某次崩溃是不是 JIT 引起的。
- `launch --mobile` / `--pc` —— 覆盖 `deviceInfo.deviceType` 的自动判决。

## 2. 三条证据通道

缺一条就可能什么都看不到 —— 这个移植最难的失败恰好是**不留日志**的那种。

| 通道 | 位置 | 装的是 |
| --- | --- | --- |
| hilog | `run_device.py logs`，原始流全量存 `build/device/hilog-*.txt` | ArkTS 阶段（tag `GameAbility`/`Exit`）、native 的 `SDL_Log` 镜像（tag `ArkLauncherPro`）、SDL 自己的启动日志（tag `SDL/STARTUP`）。镜像在启动与失败路径上全量；游戏接管画面（stage 2）后只留 WARN 以上，`launch --devlog` 恢复全量并逐条打印输入事件 |
| `stdout.log` / `stderr.log` | 应用 filesDir，`run_device.py pull` 取回 | JVM 与游戏自己的输出。`stderr.log` 是 JVM 拒绝某个选项时唯一说话的地方 |
| `crash.txt` | 同上 | bootstrap 的信号处理器在 re-raise 之前写的现场 |

应用看到的沙箱路径是 `/data/storage/el2/base/files`，**hdc 看到的是**
`/data/app/el2/100/base/com.unciv.harmonyos/files`。`pull` 默认走后者，可用 `--data-dir` 覆盖。

上一场的三份证据会被重命名成 `.prev` 而不是删掉（`main.c` 的 `rotate_evidence()`），
`pull` 一并取回。**崩溃之后紧接着又点了一次开始游戏，现场就只剩 `.prev` 那一份。**

## 3. 阶段判读

`GameAbility` 每 250 ms 轮询一次 `getLaunchResult()`，阶段变化会打 `stage -> N`。

| stage | 含义 | 正常停留 |
| --- | --- | --- |
| 0 NONE | 计划已交native，SDL 线程还没跑到 | 极短 |
| 1 JVM | `JNI_CreateJavaVM` 已返回 | 数秒 |
| 2 GAME | `HarmonyLauncher.main()` 已被调起 | 之后进度条让位 |
| 3 FAILED | 看 `exitCode` | — |

**stage 停在 0 而进程没了** = `JNI_CreateJavaVM` 内部当场停死。这正是 `getLaunchResult()`
存在的理由：那种失败不留日志、不留 faultlog、不留返回码，「stage 没动 + 进程消失」是
唯一能识别它的办法。此时去看 `crash.txt` 与系统的 cppcrash 转储。

stage 到 2 只说明入口方法被调起，窗口还没建出来 —— 黑屏一两秒是正常的。

## 4. 退出码对照

码表与 `host/entry/src/main/resources/base/element/string.json` 的 `exit_code_*` 一致。

| 码 | 含义 | 先看哪里 |
| --- | --- | --- |
| 1 | 锚库 `libjvm.so` 加载不了 | hilog 里 `paths.c` 打的锚库路径；`anchor-target.txt` 与设备上 `libjvm_real.so` 的实际落点是否一致 |
| 2 | 锚库里找不到 `JNI_CreateJavaVM` | 锚库是不是被 strip 或换成了 stub |
| 3 | 模块镜像缺失 | HAP 里 `jdk/lib/modules` 是否存在且大小正确（应为 26,887,822 字节） |
| 4 | 时区库缺失 | HAP 里 `jdk/lib/tzdb.dat` |
| 5 | 游戏 jar 缺失或不是 jar | `launcher/unciv.jar.so`；判据是 `PK` 魔数不是扩展名 |
| 6 | JVM 拒绝启动 | **`stderr.log`**，它会指名被拒的那个选项 |
| 7 | 沙箱目录解析不出来 | hilog 里 `discover_paths()` 那几行 |
| 8 | native 没收到启动计划 | `setLaunchPlan` 是否抛异常；ArkTS 的 `launch plan handed to native` 有没有打出来 |
| 9 | `HarmonyLauncher` 不在 classpath 上 | fat jar 是否真的重编过 |
| 10 | 没有 `main(String[])` | 同上 |
| 11 | 参数数组构造失败 | 罕见，看 hilog |
| 12 | Unciv 启动时抛异常 | **`stdout.log`** 里的 Java 栈 |
| 其它 | 进程在 JVM 报告任何东西之前就停了 | 通常是 `JNI_CreateJavaVM` 里的 SIGILL，见 §3 |

**`Failed setting boot class path.`**（在 `stdout.log`，进程一秒内消失、面板都来不及弹）
是这一类里唯一有明文的一种。HotSpot 在 `os::init_system_properties_values()` 里从
**libjvm 自己的加载路径**剥三层分量推出 java.home，再 `stat <java.home>/lib/modules`；
这发生在 `-Djava.home` 被解析**之前**，所以传什么属性都救不回来，`realpath` 也让符号链接
绕不过去。唯一的出路是 bundle 里真有那个文件：`jdk/lib/modules` 必须用真名，
而 hvigor 默认只收 `**/*.so*` —— 靠 `build-profile.json5` 的
`buildOption.nativeLib.collectAllLibs: true` 放宽到 `**/*`。
`check_java_home()` 现在会在 `JNI_CreateJavaVM` 之前先查一遍，把这种沉默失败变成码 3。

## 5. 两个必须先确认的判决

**① 可执行内存。** hilog 里必有一行：

```
 exec-memory probe: anonymous RWX available -- JIT kept
```

若是 `refused -- the JVM will be forced to -Xint`，说明 ACL 没生效 —— 回去查 profile 的
`acls`，而不是查代码。后面还会跟一行 `!! executable memory unavailable -- FORCING -Xint`。
`-Xint` 下游戏能跑但慢一个数量级，**不要拿它当性能基线**。

**② SDL 单例。** `game.c` 会打一段 `--- configuring SDL ---`，比对 launcher 与游戏两侧
`SDL_GetHint` / `SDL_LoadObject` 的函数地址。**两侧地址必须相同**；不同就是 libSDL3.so
被映射了两次，会有两个事件队列，症状是输入莫名其妙地丢。

## 6. 已知缺口

- **输入法文本输入未接通。** SDL 目前从按键合成字符（`SDL_openharmony.c:829–844`），
  中文与软键盘输入不工作。改名、搜索这类文本框只能收 ASCII。
- 未做实机验证的部分：存档导入导出的文件对话框联调、mods 加载路径。

## 7. 一次验证要记下什么

- `info` 的四个字段（形态 / API / ABI / UDID）
- 用的是哪套签名（社区根还是华为根）
- exec-memory 判决那一行
- 冷启动到 stage 2 的墙钟时间
- 退出码，以及退出是否走了完整握手（`acked exit` 那一行在 `stderr.log` 里；
  带 `--devlog` 启动时也在 hilog 里。只有 ack 没有 `terminateSelf` 会被系统归档成 "Cpp Crash"）
- `build/device/` 下的 hilog 原始流与 pull 回来的三份日志