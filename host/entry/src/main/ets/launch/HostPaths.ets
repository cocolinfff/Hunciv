import { common } from '@kit.AbilityKit';
import { i18n } from '@kit.LocalizationKit';
import { fileIo } from '@kit.CoreFileKit';

/**
 * 宿主侧的路径与语言。
 *
 * 两条根，来源不同，不能混：
 *   HAP 库区  <bundleCodeDir>/libs/arm64   只读、可执行。JDK、锚库、natives、游戏 jar 都在这。
 *   应用沙箱  applicationContext.filesDir  可写、不可执行。存档、日志、装配出来的 java.home。
 *
 * 目录名 arm64 而不是 arm64-v8a：HAP 内是后者，装到设备上被重命名成前者。
 * 写错不会报错，只会让 fopen 说「文件不存在」。
 */

/** 游戏 jar 在包里的名字。hvigor 只搬文件名含 ".so" 的东西，所以 jar 也带这个后缀。
 *  它仍然是个 zip，native 的 is_readable_jar() 查的是 "PK" 魔数而不是扩展名。 */
const GAME_JAR_NAME: string = 'unciv.jar.so';

export function bundleLibDir(context: common.UIAbilityContext): string {
  return context.bundleCodeDir + '/libs/arm64';
}

export function gameJarPath(context: common.UIAbilityContext): string {
  return bundleLibDir(context) + '/launcher/' + GAME_JAR_NAME;
}

/** 应用级 filesDir，不是模块级的 haps/<模块>/files —— 后者在双 HAP 下会错位。
 *  native 的 discover_paths() 用平台 C API 取的是同一个目录。 */
export function dataRoot(context: common.UIAbilityContext): string {
  return context.getApplicationContext().filesDir;
}

export function jarPresent(path: string): boolean {
  try {
    return fileIo.accessSync(path);
  } catch (e) {
    return false;
  }
}

/** 系统语言拆成 Java 认的两段。
 *  getSystemLocale() 给的是 "zh-Hans-CN" 这种带文字系统的标签，而 -Duser.language
 *  只认 [A-Za-z]{2,3}、-Duser.country 只认 [A-Za-z]{2}（plan.c 会校验并拒绝别的）。
 *  所以取首段作语言、末段作地区，中间的书写系统丢掉。 */
export class GameLocale {
  lang: string = '';
  country: string = '';
}

export function systemGameLocale(): GameLocale {
  const out: GameLocale = new GameLocale();
  let tag: string = '';
  try {
    tag = i18n.System.getSystemLocale();
  } catch (e) {
    return out;
  }
  const parts: string[] = tag.split('-');
  if (parts.length === 0) {
    return out;
  }
  const lang: string = parts[0];
  if (lang.length >= 2 && lang.length <= 3 && isAlpha(lang)) {
    out.lang = lang;
  }
  if (parts.length >= 2) {
    const country: string = parts[parts.length - 1];
    if (country.length === 2 && isAlpha(country)) {
      out.country = country;
    }
  }
  return out;
}

function isAlpha(s: string): boolean {
  for (let i = 0; i < s.length; i++) {
    const c: string = s.charAt(i);
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'))) {
      return false;
    }
  }
  return true;
}