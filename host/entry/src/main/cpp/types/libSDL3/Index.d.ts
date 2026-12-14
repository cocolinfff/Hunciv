/* SDL3's ArkTS entry point (SDL_JS_ProvideArkTSObjects in SDL_openharmony.c).
 * Five arguments, in the order argv[0..4] are read; a different count calls exit(1).
 * The published SDL declaration lists three -- it predates the pointer and IME objects. */

import { UIAbility, abilityAccessCtrl } from '@kit.AbilityKit';
import { i18n } from '@kit.LocalizationKit';
import { inputMethod } from '@kit.IMEKit';

/* SDL calls setPointerVisibleSync *on* this object. ArkTS forbids handing over the
 * pointer namespace itself (arkts-no-ns-as-obj), so the host passes a wrapper. */
export interface PointerControl {
  setPointerVisibleSync(visible: boolean): void;
}

export const provideArkTSObjects: (
  ability: UIAbility,
  atManager: abilityAccessCtrl.AtManager,
  locale: i18n.System,
  pointerControl: PointerControl,
  imeController: inputMethod.InputMethodController
) => void;