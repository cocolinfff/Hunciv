/* Declarations for the bootstrap NAPI module (runtime/cpp/napi_init.c).
 * Field names and types must match plan.c exactly -- it reads them by name. */

export interface LaunchPlanArg {
  gameJar: string;
  modsDir: string;
  userHome: string;
  localeLang: string;
  localeCountry: string;
  mobile: boolean;
  execMemOk: boolean;
  devNogame: boolean;
  devNohandlers: boolean;
  devMinimal: boolean;
  devNoexec: boolean;
  extraOpts: string[];
}

export interface LaunchResult {
  stage: number;
  exitCode: number;
  finished: number;
  valid: number;
}

export interface BridgeRequestArg {
  kind: number;
  id: number;
  name: string;
  mime: string;
  data: ArrayBuffer | null;
}

export const setLaunchPlan: (plan: LaunchPlanArg) => void;
export const getLaunchResult: () => LaunchResult;
export const ackExit: () => void;
export const registerBridge: (callback: (req: BridgeRequestArg) => void) => void;
export const resolveBridge: (id: number, ok: boolean, location?: string,
                             data?: ArrayBuffer | number[] | null) => void;
export const probeExecMemory: () => boolean;