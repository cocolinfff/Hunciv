import { common } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { FailurePanel } from '../ui/FailurePanel';
import { terminateGame } from '../launch/Exit';

const DOMAIN: number = 0x0000;
const TAG: string = 'GamePage';

/**
 * 把焦点要回来的重试时刻（毫秒）。一次不够 —— 挂载、surface 重建、输入法上树
 * 都可能把焦点挪走。只有获焦的 XComponent 才走 native 的按键回调，焦点丢了的表现是
 * 「打过一次字之后按键全部失灵」。
 */
const FOCUS_RETRY_MS: number[] = [0, 120, 400, 900];

/**
 * 游戏页。三层叠在一起：
 *   Stack
 *     ├── XComponent    游戏画面。SDL 由它挂载，main() 由此被执行
 *     ├── 进度文字       JVM 起来之前显示
 *     └── FailurePanel  启动失败时盖在最上面
 *
 * XComponent 一旦挂载就不能摘 —— 摘掉会拆掉 surface，游戏侧不会重建。
 * 所以失败时不是卸载它，而是在上面盖一层面板。
 */
@Entry
@Component
struct Index {
  @StorageLink('hv.showProgress') showProgress: boolean = true;
  @StorageLink('hv.stageText') stageText: string = '';
  @StorageLink('hv.showPanel') showPanel: boolean = false;
  @StorageLink('hv.panelTitle') panelTitle: string = '';
  @StorageLink('hv.panelDetail') panelDetail: string = '';
  @StorageLink('hv.panelHint') panelHint: string = '';

  aboutToAppear(): void {
    /* 沉浸在这里再摆一次。Ability 里那次用的是 getMainWindowSync()，取到的是窗口阶段
     * 刚建出来的那一个；页面起来之后真正承载画面的是「最后一个窗口」。 */
    try {
      const ctx = getContext(this) as common.UIAbilityContext;
      window.getLastWindow(ctx).then((win: window.Window) => {
        win.setWindowLayoutFullScreen(true);
        win.setWindowSystemBarEnable([]);
      }).catch((e: Error) => {
        hilog.warn(DOMAIN, TAG, 'page-level immersive failed: %{public}s', e.message);
      });
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'could not reach the context');
    }
  }

  private claimGameFocus(): void {
    for (let i = 0; i < FOCUS_RETRY_MS.length; i++) {
      setTimeout(() => {
        if (this.showPanel) {
          return;
        }
        try {
          this.getUIContext().getFocusController().requestFocus('SDL_XComponent');
        } catch (e) {
          hilog.debug(DOMAIN, TAG, 'SDL_XComponent not focusable yet');
        }
      }, FOCUS_RETRY_MS[i]);
    }
  }

  /** 系统返回键 / 侧滑。返回 true 拦下来 —— 交给系统处理就等于退出应用，
   *  而游戏自己要用 ESC。退出走失败面板或游戏内的退出项。 */
  onBackPress(): boolean {
    return true;
  }

  build() {
    Stack() {
      XComponent({
        id: 'SDL_XComponent',
        type: XComponentType.SURFACE,
        libraryname: 'SDL3',
      })
        .id('SDL_XComponent')
        .focusable(true)
        .defaultFocus(true)
        .width('100%')
        .height('100%')
        .onAppear(() => {
          hilog.info(DOMAIN, TAG, 'XComponent appeared -- SDL is taking over');
          this.claimGameFocus();
        })
        .onDestroy(() => {
          hilog.warn(DOMAIN, TAG, 'XComponent destroyed');
        })
        .onKeyPreIme((_e: KeyEvent) => {
          return false;
        })

      if (this.showProgress && !this.showPanel) {
        Column() {
          LoadingProgress()
            .width(48)
            .height(48)
            .color('#FFFFFF')
            .margin({ bottom: 18 })
          Text(this.stageText)
            .fontSize(15)
            .fontColor('#FFFFFF')
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .alignItems(HorizontalAlign.Center)
        .backgroundColor('#000000')
      }

      if (this.showPanel) {
        FailurePanel({
          title: this.panelTitle,
          detail: this.panelDetail,
          hint: this.panelHint,
          actionLabel: $r('app.string.launch_failed_close'),
          onAction: () => {
            AppStorage.setOrCreate('hv.showPanel', false);
            terminateGame(getContext(this) as common.UIAbilityContext);
          },
        })
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor(Color.Black)
  }
}