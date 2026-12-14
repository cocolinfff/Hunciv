import { common } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import launchNative from 'libmain.so';

const DOMAIN: number = 0x0000;
const TAG: string = 'Exit';

/**
 * 退出握手。两个动作都要做，缺一个就不是正常退出：
 *   terminateSelf()  让框架把 ability 带下去
 *   ackExit()        让 native 结束那 30 秒的等待并 _exit
 * 只 ack 的话进程会在 ability 还活着时结束，系统把这次退出归档成 "Cpp Crash"。
 *
 * 页面和 ability 都要用它（失败面板在页面上），所以放在这里而不是各写一份。
 */
export function terminateGame(context: common.UIAbilityContext): void {
  context.terminateSelf().catch((e: Error) => {
    hilog.warn(DOMAIN, TAG, 'terminateSelf failed: %{public}s', e.message);
  });
  try {
    launchNative.ackExit();
    hilog.info(DOMAIN, TAG, 'acked exit');
  } catch (e) {
    hilog.warn(DOMAIN, TAG, 'ackExit failed: %{public}s', JSON.stringify(e));
  }
}