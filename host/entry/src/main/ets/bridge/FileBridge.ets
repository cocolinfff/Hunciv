import { common } from '@kit.AbilityKit';
import { fileIo, picker } from '@kit.CoreFileKit';
import { display } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { BusinessError } from '@kit.BasicServicesKit';
import launchNative from 'libmain.so';

const DOMAIN: number = 0x0000;
const TAG: string = 'FileBridge';

/** 与 runtime/cpp/bridge.c 的 BRIDGE_* 一一对应。改一边必须改另一边。 */
const PICK_READ: number = 1;
const PICK_SAVE: number = 2;
const COMMIT_SAVE: number = 3;
const SCREEN_BOUNDS: number = 4;

/** native 投递过来的请求形状。字段名由 bridge.c 的 call_js() 决定。 */
export class BridgeRequest {
  kind: number = 0;
  id: number = 0;
  name: string = '';
  mime: string = '';
  data: ArrayBuffer | null = null;
}

/**
 * 游戏线程要文件对话框，而 DocumentViewPicker 只能在 ArkTS 侧跑。
 *
 * 请求经 napi_threadsafe_function 投递到这里，游戏线程在条件变量上等。所以每个分支
 * 无论成败都必须调一次 resolveBridge —— 漏掉一次，游戏线程就永远等下去。
 *
 * 保存是两步：先 PICK_SAVE 让玩家选目标，之后 COMMIT_SAVE 才带着字节回来。
 * 中间隔着游戏自己的序列化，所以选中的 URI 必须在这里存住 —— bridge.c 的
 * commitSave 只传数据，不传位置。
 */
export class FileBridge {
  private context: common.UIAbilityContext;
  private pendingSaveUri: string = '';

  constructor(context: common.UIAbilityContext) {
    this.context = context;
  }

  handle(req: BridgeRequest): void {
    if (req.kind === PICK_READ) {
      this.pickAndRead(req.id);
    } else if (req.kind === PICK_SAVE) {
      this.pickSaveTarget(req.id, req.name, req.mime);
    } else if (req.kind === COMMIT_SAVE) {
      this.commitSave(req.id, req.data);
    } else if (req.kind === SCREEN_BOUNDS) {
      this.screenBounds(req.id);
    } else {
      hilog.warn(DOMAIN, TAG, 'unknown bridge kind %{public}d', req.kind);
      launchNative.resolveBridge(req.id, false);
    }
  }

  /** 屏幕尺寸。HarmonyLauncher 在建窗口之前就要它，所以不能问 window，只能问 display。 */
  private screenBounds(id: number): void {
    let w: number = 0;
    let h: number = 0;
    try {
      const d: display.Display = display.getDefaultDisplaySync();
      w = d.width;
      h = d.height;
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'getDefaultDisplaySync failed: %{public}s', JSON.stringify(e));
    }
    launchNative.resolveBridge(id, true, '', [w, h]);
  }

  private async pickAndRead(id: number): Promise<void> {
    let uri: string = '';
    try {
      const docPicker: picker.DocumentViewPicker = new picker.DocumentViewPicker(this.context);
      const options: picker.DocumentSelectOptions = new picker.DocumentSelectOptions();
      options.maxSelectNumber = 1;
      const uris: string[] = await docPicker.select(options);
      if (uris.length > 0) {
        uri = uris[0];
      }
    } catch (e) {
      /* 玩家取消也走这里（picker 抛 13900042 / 用户取消）。不是错误，回 false 让游戏侧
       * 表达成 Cancelled。 */
      hilog.info(DOMAIN, TAG, 'select cancelled or failed: %{public}s', JSON.stringify(e));
    }
    if (uri === '') {
      launchNative.resolveBridge(id, false);
      return;
    }

    try {
      const file: fileIo.File = fileIo.openSync(uri, fileIo.OpenMode.READ_ONLY);
      const size: number = fileIo.statSync(file.fd).size;
      const buffer: ArrayBuffer = new ArrayBuffer(size);
      fileIo.readSync(file.fd, buffer);
      fileIo.closeSync(file);
      launchNative.resolveBridge(id, true, displayName(uri), buffer);
    } catch (e) {
      const err: BusinessError = e as BusinessError;
      hilog.error(DOMAIN, TAG, 'read %{public}s failed: %{public}d %{public}s',
        uri, err.code, err.message);
      launchNative.resolveBridge(id, false);
    }
  }

  private async pickSaveTarget(id: number, name: string, mime: string): Promise<void> {
    let uri: string = '';
    try {
      const docPicker: picker.DocumentViewPicker = new picker.DocumentViewPicker(this.context);
      const options: picker.DocumentSaveOptions = new picker.DocumentSaveOptions();
      options.newFileNames = [name];
      const suffix: string = suffixFor(name, mime);
      if (suffix !== '') {
        options.fileSuffixChoices = [suffix];
      }
      const uris: string[] = await docPicker.save(options);
      if (uris.length > 0) {
        uri = uris[0];
      }
    } catch (e) {
      hilog.info(DOMAIN, TAG, 'save cancelled or failed: %{public}s', JSON.stringify(e));
    }
    if (uri === '') {
      this.pendingSaveUri = '';
      launchNative.resolveBridge(id, false);
      return;
    }
    this.pendingSaveUri = uri;
    launchNative.resolveBridge(id, true, displayName(uri));
  }

  private commitSave(id: number, data: ArrayBuffer | null): void {
    const uri: string = this.pendingSaveUri;
    this.pendingSaveUri = '';
    if (uri === '' || data === null) {
      launchNative.resolveBridge(id, false);
      return;
    }
    try {
      const file: fileIo.File = fileIo.openSync(uri,
        fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
      fileIo.writeSync(file.fd, data);
      fileIo.closeSync(file);
      launchNative.resolveBridge(id, true);
    } catch (e) {
      const err: BusinessError = e as BusinessError;
      hilog.error(DOMAIN, TAG, 'write %{public}s failed: %{public}d %{public}s',
        uri, err.code, err.message);
      launchNative.resolveBridge(id, false);
    }
  }
}

/** URI 的最后一段就是文件名，只是被百分号编码过。给玩家看的是这个名字，不是 URI。 */
function displayName(uri: string): string {
  const slash: number = uri.lastIndexOf('/');
  const raw: string = slash >= 0 ? uri.substring(slash + 1) : uri;
  try {
    return decodeURIComponent(raw);
  } catch (e) {
    return raw;
  }
}

/** picker 的后缀过滤。名字里带了扩展名就用它，否则按 mime 推。
 *  两个都推不出来就不设过滤 —— 宁可让玩家看到所有文件，也不要把合法的那个藏起来。 */
function suffixFor(name: string, mime: string): string {
  const dot: number = name.lastIndexOf('.');
  if (dot >= 0 && dot < name.length - 1) {
    return name.substring(dot);
  }
  if (mime === 'application/json') {
    return '.json';
  }
  if (mime === 'application/gzip') {
    return '.gz';
  }
  if (mime === 'application/zip') {
    return '.zip';
  }
  return '';
}