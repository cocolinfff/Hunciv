/**
 * 启动失败面板。盖在游戏画面之上，XComponent 保持挂载 —— 摘掉它会拆掉 surface，
 * 而游戏侧不会重建。
 *
 * 它必须在进程还活着的时候显示：native 置 finished 之后会等 ArkTS ack，最长 30 秒。
 * 玩家点掉面板才 ack，所以这段时间进程不会走。
 */
@Component
export struct FailurePanel {
  @Prop title: string = '';
  @Prop detail: string = '';
  @Prop hint: string = '';
  @Prop actionLabel: ResourceStr = '';
  onAction: () => void = () => {};

  build() {
    Column() {
      Text(this.title)
        .fontSize(22)
        .fontWeight(FontWeight.Bold)
        .fontColor('#FFFFFF')
        .margin({ bottom: 16 })

      Text(this.detail)
        .fontSize(16)
        .fontColor('#FFB4AB')
        .textAlign(TextAlign.Center)
        .margin({ bottom: 12 })

      Text(this.hint)
        .fontSize(13)
        .fontColor('#AAAAAA')
        .textAlign(TextAlign.Center)
        .margin({ bottom: 28 })

      Button(this.actionLabel)
        .fontSize(16)
        .onClick(() => {
          this.onAction();
        })
    }
    .width('100%')
    .height('100%')
    .padding(32)
    .justifyContent(FlexAlign.Center)
    .alignItems(HorizontalAlign.Center)
    .backgroundColor('#E0000000')
  }
}