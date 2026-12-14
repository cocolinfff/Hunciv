import { AbilityConstant, UIAbility, abilityAccessCtrl, common, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { i18n } from '@kit.LocalizationKit';
import { inputMethod } from '@kit.IMEKit';
import { deviceInfo } from '@kit.BasicServicesKit';
import pointer from '@ohos.multimodalInput.pointer';

import sdl, { PointerControl } from 'libSDL3.so';
import launchNative from 'libmain.so';

import { LaunchPlan, STAGE_NONE, STAGE_JVM, STAGE_GAME, STAGE_FAILED, exitCodeReasonKey } from '../launch/LaunchPlan';
import { gameJarPath, dataRoot, jarPresent, systemGameLocale, GameLocale } from '../launch/HostPaths';
import { FileBridge, BridgeRequest } from '../bridge/FileBridge';
import { terminateGame } from '../launch/Exit';

const DOMAIN: number = 0x0000;
const TAG: string = 'GameAbility';

/** 轮询间隔。native 侧没有回调通道，stage 只能被问出来。 */
const POLL_MS: number = 250;

/* SDL 要一个能调 setPointerVisibleSync 的对象，而 ArkTS 不许把命名空间当对象递出去。 */
class PointerBridge implements PointerControl {
  setPointerVisibleSync(visible: boolean): void {
    pointer.setPointerVisibleSync(visible);
  }
}

/**
 * 游戏宿主。
 *
 * 启动顺序承重，四步不能换：
 *   ① 组装 LaunchPlan（路径、语言、可执行内存判决）
 *   ② setLaunchPlan() —— 必须在 XComponent 挂载之前返回
 *   ③ provideArkTSObjects() —— SDL 拿 ability / 权限 / 语言 / 指针 / 输入法
 *   ④ registerBridge() —— 游戏线程的文件对话框通道
 * 之后页面挂载 XComponent，SDL 才起线程跑 main()。线程创建构成 happens-before，
 * 所以 main() 读到的一定是写完的计划。
 *
 * 退出同样承重：native 置 finished 之后等 ack，最长 30 秒。只 ack 不 terminateSelf
 * 会让进程在 ability 还活着时结束，系统把这次退出归档成 "Cpp Crash"。两个都要做。
 */
export default class GameAbility extends UIAbility {
  private pollTimer: number = -1;
  private lastStage: number = -1;
  private finishedHandled: boolean = false;
  private bridge: FileBridge | null = null;

  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    const plan: LaunchPlan = this.buildPlan(want);

    /* 没有游戏包就不是启动请求（最典型：从最近任务列表点回来）。
     * 判据是 gameJar 而不是 native 的 valid —— setLaunchPlan 一旦被调，valid 就置 1，
     * 哪怕传进去的是字段全空的计划。 */
    if (plan.gameJar === '' || !jarPresent(plan.gameJar)) {
      hilog.error(DOMAIN, TAG, 'game jar missing: %{public}s', plan.gameJar);
      AppStorage.setOrCreate('hv.panelTitle', this.str('launch_failed_title'));
      AppStorage.setOrCreate('hv.panelDetail', this.str('exit_code_5'));
      AppStorage.setOrCreate('hv.panelHint', this.str('launch_failed_hint'));
      AppStorage.setOrCreate('hv.showPanel', true);
      AppStorage.setOrCreate('hv.showProgress', false);
      /* 面板要留给玩家看，所以不能在这里 terminateSelf —— 那会在它渲染出来之前
       * 把 ability 拆掉，表现为「一秒闪退、没有任何汇报」。关闭由 FailurePanel 走
       * terminateGame()。没有 native 在跑，ackExit 只是置个开关，无害。 */
      return;
    }

    try {
      launchNative.setLaunchPlan(plan);
      hilog.info(DOMAIN, TAG, 'launch plan handed to native');
    } catch (e) {
      hilog.error(DOMAIN, TAG, 'setLaunchPlan failed: %{public}s', JSON.stringify(e));
    }

    /* 参数个数固定为 5，少一个 SDL 直接 exit(1)。顺序照抄 SDL_openharmony.c
     * 里 argv[0..4] 的读取顺序。第四个传命名空间本身而不是那个函数：
     * SDL 侧是 CallNapiMethod(pointer, "setPointerVisibleSync")，传函数就查不到方法。 */
    try {
      sdl.provideArkTSObjects(this,
        abilityAccessCtrl.createAtManager(),
        i18n.System,
        new PointerBridge(),
        inputMethod.getController());
      hilog.info(DOMAIN, TAG, 'ArkTS objects provided to SDL');
    } catch (e) {
      hilog.error(DOMAIN, TAG, 'provideArkTSObjects failed: %{public}s', JSON.stringify(e));
    }

    this.bridge = new FileBridge(this.context);
    try {
      launchNative.registerBridge((req: BridgeRequest) => {
        if (this.bridge !== null) {
          this.bridge.handle(req);
        } else {
          launchNative.resolveBridge(req.id, false);
        }
      });
      hilog.info(DOMAIN, TAG, 'file bridge registered');
    } catch (e) {
      hilog.error(DOMAIN, TAG, 'registerBridge failed: %{public}s', JSON.stringify(e));
    }

    AppStorage.setOrCreate('hv.stageText', this.stageText(STAGE_NONE));
    AppStorage.setOrCreate('hv.showProgress', true);
    AppStorage.setOrCreate('hv.showPanel', false);
    AppStorage.setOrCreate('hv.panelTitle', '');
    AppStorage.setOrCreate('hv.panelDetail', '');
    AppStorage.setOrCreate('hv.panelHint', '');

    this.startPolling();
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    /* 沉浸要摆两次：这里一次用 getMainWindowSync()，页面起来之后再一次用
     * getLastWindow()。XComponent 挂载会再动一次窗口，所以 loadContent 之后
     * 还要补一次。 */
    this.applyImmersive(windowStage);
    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        hilog.error(DOMAIN, TAG, 'loadContent failed: %{public}d %{public}s', err.code, err.message);
        return;
      }
      this.applyImmersive(windowStage);
    });
  }

  onWindowStageDestroy(): void {
    this.stopPolling();
  }

  onDestroy(): void {
    this.stopPolling();
    /* 兜底：面板还在等玩家点掉时系统把 ability 收了，不能让 native 白等 30 秒。 */
    try {
      launchNative.ackExit();
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'ackExit on destroy failed: %{public}s', JSON.stringify(e));
    }
  }

  private applyImmersive(windowStage: window.WindowStage): void {
    try {
      const win: window.Window = windowStage.getMainWindowSync();
      win.setWindowLayoutFullScreen(true);
      win.setWindowSystemBarEnable([]);
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'immersive apply failed: %{public}s', JSON.stringify(e));
    }
  }

  private buildPlan(want: Want): LaunchPlan {
    const plan: LaunchPlan = new LaunchPlan();
    plan.gameJar = gameJarPath(this.context);
    plan.userHome = dataRoot(this.context);

    const locale: GameLocale = systemGameLocale();
    plan.localeLang = locale.lang;
    plan.localeCountry = locale.country;

    /* 平板态要触屏操作与 UI 缩放，PC 态要键鼠。2in1 默认按 PC 走 —— 那是本移植的
     * 主目标；平板态由 want 参数显式指定，实机上再按键盘有无自动判。 */
    plan.mobile = deviceInfo.deviceType === 'tablet';

    try {
      plan.execMemOk = launchNative.probeExecMemory() as boolean;
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'probeExecMemory failed: %{public}s', JSON.stringify(e));
      plan.execMemOk = false;
    }

    const params: Record<string, Object> | undefined = want.parameters;
    if (params !== undefined) {
      const jar: Object | undefined = params['gameJar'];
      if (typeof jar === 'string' && jar !== '') {
        plan.gameJar = jar;
      }
      const mobile: Object | undefined = params['mobile'];
      if (typeof mobile === 'boolean') {
        plan.mobile = mobile;
      }
      const nogame: Object | undefined = params['devNogame'];
      if (typeof nogame === 'boolean') {
        plan.devNogame = nogame;
      }
      const noexec: Object | undefined = params['devNoexec'];
      if (typeof noexec === 'boolean') {
        plan.devNoexec = noexec;
      }
      const devlog: Object | undefined = params['devLog'];
      if (typeof devlog === 'boolean') {
        plan.devLog = devlog;
      }
      /* 一条一个键，值不带前导 '-'：aa 把带空格的值拆成多个参数，又把 '-' 开头的值
       * 当成自己的选项，两种写法都会让 --ps 报 "invalid number of parameters"。 */
      for (let i = 0; i < 32; i++) {
        const opt: Object | undefined = params[`jvmOpt${i}`];
        if (typeof opt === 'string' && opt !== '') {
          plan.extraOpts.push('-' + opt);
        }
      }
    }

    hilog.info(DOMAIN, TAG, 'plan: jar=%{public}s home=%{public}s mobile=%{public}s exec=%{public}s',
      plan.gameJar, plan.userHome, plan.mobile ? 'yes' : 'no', plan.execMemOk ? 'yes' : 'no');
    return plan;
  }

  private startPolling(): void {
    this.stopPolling();
    this.pollTimer = setInterval(() => {
      this.pollOnce();
    }, POLL_MS);
  }

  private stopPolling(): void {
    if (this.pollTimer !== -1) {
      clearInterval(this.pollTimer);
      this.pollTimer = -1;
    }
  }

  private pollOnce(): void {
    /* 不写成 `let r: LaunchResult = ...`：native 返回的对象与本地类结构相同但不同名，
     * ArkTS 禁止结构类型。所以只把需要的三个数字取出来，全程不碰那个对象类型。 */
    let stage: number = STAGE_NONE;
    let exitCode: number = 0;
    let finished: number = 0;
    try {
      const r = launchNative.getLaunchResult();
      stage = r.stage;
      exitCode = r.exitCode;
      finished = r.finished;
    } catch (e) {
      hilog.error(DOMAIN, TAG, 'getLaunchResult threw: %{public}s', JSON.stringify(e));
      return;
    }

    if (stage !== this.lastStage) {
      this.lastStage = stage;
      AppStorage.setOrCreate('hv.stageText', this.stageText(stage));
      hilog.info(DOMAIN, TAG, 'stage -> %{public}d', stage);
    }

    /* 游戏接管画面之后进度文字就该让位。stage 到 GAME 只说明入口方法被调起，
     * 窗口还没建出来，所以这里再等一拍 —— 但进度条盖着黑屏比盖着游戏画面好。 */
    if (stage === STAGE_GAME) {
      AppStorage.setOrCreate('hv.showProgress', false);
    }

    if (finished === 1 && !this.finishedHandled) {
      this.finishedHandled = true;
      this.stopPolling();
      if (exitCode === 0) {
        this.terminateNow();
      } else {
        hilog.error(DOMAIN, TAG, 'launch failed with exit code %{public}d', exitCode);
        AppStorage.setOrCreate('hv.showProgress', false);
        AppStorage.setOrCreate('hv.panelTitle', this.str('launch_failed_title'));
        AppStorage.setOrCreate('hv.panelDetail', this.str(exitCodeReasonKey(exitCode)));
        AppStorage.setOrCreate('hv.panelHint', this.str('launch_failed_hint'));
        AppStorage.setOrCreate('hv.showPanel', true);
      }
    }
  }

  /** 玩家点掉失败面板。native 还在等这个 ack。 */
  private terminateNow(): void {
    terminateGame(this.context);
  }

  private stageText(stage: number): string {
    if (stage === STAGE_JVM) {
      return this.str('launch_stage_jvm');
    }
    if (stage === STAGE_GAME) {
      return this.str('launch_stage_game');
    }
    if (stage === STAGE_FAILED) {
      return this.str('launch_failed_title');
    }
    return this.str('launch_stage_idle');
  }

  private str(key: string): string {
    return resolveString(this.context, key);
  }
}

/** 资源名 → 文案。$r 需要编译期常量，所以按名字查 resourceManager。 */
function resolveString(context: common.UIAbilityContext, key: string): string {
  try {
    return context.resourceManager.getStringByNameSync(key);
  } catch (e) {
    hilog.warn(DOMAIN, TAG, 'string %{public}s not found', key);
    return key;
  }
}