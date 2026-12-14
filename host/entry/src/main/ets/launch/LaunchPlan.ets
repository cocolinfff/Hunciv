/**
 * LaunchPlan —— ArkTS 与 native 之间唯一的数据通道。
 *
 * 字段名与 runtime/cpp/plan.c 里 read_string_prop / read_bool_prop 的取值一一对应，
 * 改一边必须改另一边：对不上的字段会被静默丢弃，症状是「传了却不生效」。
 *
 * 写入顺序承重：GameAbility 先调 setLaunchPlan()，返回之后才让 XComponent 挂载。
 * SDL 另起线程跑 main()，线程创建构成 happens-before，所以 main() 读到的一定是
 * 写完的计划，不需要额外同步。
 */

/** g_plan.stage 的取值，与 globals.h 的 PLAN_STAGE_* 对齐。 */
export const STAGE_NONE: number = 0;
export const STAGE_JVM: number = 1;
export const STAGE_GAME: number = 2;
export const STAGE_FAILED: number = 3;

export class LaunchPlan {
  /** 游戏 fat jar 的绝对路径。空串 = 没有游戏可启动，native 当场拒绝。 */
  gameJar: string = '';
  /** 玩家可见的 mods 目录。空串 = 让 Unciv 用自己的沙箱存储。 */
  modsDir: string = '';
  /** 本次的 -Duser.home。空串 = native 退回应用级 filesDir。 */
  userHome: string = '';
  /** 两段 locale，空串 = 不设 -Duser.language / -Duser.country。 */
  localeLang: string = '';
  localeCountry: string = '';
  /** true = 触屏操作（平板态），false = 键鼠（PC 态）。 */
  mobile: boolean = false;
  /** probeExecMemory() 的判决。false 时 native 强制 -Xint。 */
  execMemOk: boolean = false;

  devNogame: boolean = false;
  devNohandlers: boolean = false;
  devMinimal: boolean = false;
  devNoexec: boolean = false;
  /** true = 全量日志：hilog 镜像保持 INFO，输入事件逐条打印。默认只镜像 WARN 以上。 */
  devLog: boolean = false;

  /** 追加到 JVM 选项表末尾，每条 ≤ 255 字节、最多 32 条（plan.c 的上界）。 */
  extraOpts: string[] = [];
}

/** 退出码 → 资源名。码表见 jvm.c start_jvm() 与 game.c launch_game() 的注释。 */
export function exitCodeReasonKey(code: number): string {
  switch (code) {
    case 1: return 'exit_code_1';
    case 2: return 'exit_code_2';
    case 3: return 'exit_code_3';
    case 4: return 'exit_code_4';
    case 5: return 'exit_code_5';
    case 6: return 'exit_code_6';
    case 7: return 'exit_code_7';
    case 8: return 'exit_code_8';
    case 9: return 'exit_code_9';
    case 10: return 'exit_code_10';
    case 11: return 'exit_code_11';
    case 12: return 'exit_code_12';
    default: return 'exit_code_stalled';
  }
}