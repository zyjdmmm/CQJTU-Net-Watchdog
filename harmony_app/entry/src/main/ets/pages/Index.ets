import { common } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { promptAction } from '@kit.ArkUI';
import {
  ISP_OPTIONS,
  IspOption,
  PORTAL_URL,
  PROJECT_URL
} from '../service/PortalClient';
import {
  LogEntry,
  WatchdogEngine,
  WatchdogSnapshot,
  formatClock,
  formatTime
} from '../service/WatchdogEngine';

const COLOR_BLUE: string = '#2168E8';
const COLOR_INK: string = '#1A2438';
const COLOR_MUTED: string = '#64748B';
const COLOR_BG: string = '#F3F7FC';
const COLOR_CARD: string = '#FFFFFF';
const COLOR_STROKE: string = '#DCE5F1';

@Entry
@Component
struct Index {
  private engine: WatchdogEngine = WatchdogEngine.getInstance();
  private timerId: number = -1;
  private formLoaded: boolean = false;

  @State selectedTab: number = 0;
  @State state: string = 'stopped';
  @State detail: string = '';
  @State localIp: string = '';
  @State linkLabel: string = '未连接校园网';
  @State running: boolean = false;
  @State bgMessage: string = '';
  @State lastCheck: string = '—';
  @State lastRecover: string = '—';
  @State recoveries: number = 0;
  @State logPath: string = '';
  @State account: string = '';
  @State password: string = '';
  @State isp: string = 'telecom';
  @State formMessage: string = '';
  @State logs: LogEntry[] = [];

  aboutToAppear(): void {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    this.engine.attachContext(ctx);
    if (!this.formLoaded) {
      const s: WatchdogSnapshot = this.engine.getSnapshot();
      this.account = s.account;
      this.password = s.password;
      this.isp = s.isp;
      this.formLoaded = true;
    }
    this.refresh();
    this.refreshLogs();
    this.timerId = setInterval(() => {
      this.refresh();
      if (this.selectedTab === 2) {
        this.refreshLogs();
      }
    }, 600);
  }

  aboutToDisappear(): void {
    if (this.timerId >= 0) {
      clearInterval(this.timerId);
      this.timerId = -1;
    }
  }

  private refresh(): void {
    const s: WatchdogSnapshot = this.engine.getSnapshot();
    this.state = s.state;
    this.detail = s.detail;
    this.localIp = s.localIp;
    this.linkLabel = s.linkLabel;
    this.running = s.running;
    this.bgMessage = s.bgMessage;
    this.lastCheck = formatClock(s.lastCheck);
    this.lastRecover = formatClock(s.lastRecover);
    this.recoveries = s.recoveries;
    this.logPath = s.logPath;
  }

  private refreshLogs(): void {
    this.logs = this.engine.getLogEntries();
  }

  private statusTitle(): string {
    if (this.state === 'online') {
      return '在线';
    }
    if (this.state === 'recovering') {
      return '恢复中';
    }
    if (this.state === 'starting') {
      return '启动中';
    }
    if (this.state === 'offline') {
      return '已断开';
    }
    if (this.state === 'unconfigured') {
      return '未配置';
    }
    return '已停止';
  }

  private statusColor(): string {
    if (this.state === 'online') {
      return '#18A058';
    }
    if (this.state === 'recovering' || this.state === 'starting') {
      return '#E58B12';
    }
    if (this.state === 'offline') {
      return '#D9363E';
    }
    if (this.state === 'unconfigured') {
      return '#8A94A6';
    }
    return COLOR_MUTED;
  }

  private statusBg(): string {
    if (this.state === 'online') {
      return '#E8F7EE';
    }
    if (this.state === 'recovering' || this.state === 'starting') {
      return '#FFF4E0';
    }
    if (this.state === 'offline') {
      return '#FDECEC';
    }
    return '#EEF2F7';
  }

  private showToast(message: string): void {
    promptAction.showToast({ message: message, duration: 2000 });
  }

  private hostContext(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private async saveAndStart(): Promise<void> {
    const res = await this.engine.saveAndStart(this.account, this.password, this.isp);
    this.formMessage = res.ok ? '' : res.message;
    if (res.ok) {
      this.account = this.account.trim();
    }
    this.refresh();
    this.showToast(res.message);
  }

  private stopWatchdog(): void {
    this.engine.stop();
    this.refresh();
    this.showToast('看门狗已停止');
  }

  private recoverNow(): void {
    this.engine.forceRecover();
    this.refresh();
    this.showToast('正在尝试重连');
  }

  private openPortal(): void {
    this.engine.markManualAction();
    this.hostContext().openLink(PORTAL_URL, { appLinkingOnly: false }).catch((err: BusinessError) => {
      this.showToast('无法打开门户网页：' + err.message);
    });
  }

  private openProject(): void {
    this.engine.markManualAction();
    this.hostContext().openLink(PROJECT_URL, { appLinkingOnly: false }).catch((err: BusinessError) => {
      this.showToast('无法打开项目主页：' + err.message);
    });
  }

  build() {
    Column() {
      Scroll() {
        Column() {
          this.header()
          this.tabBar()
          if (this.selectedTab === 0) {
            this.statusPane()
          } else if (this.selectedTab === 1) {
            this.settingsPane()
          } else if (this.selectedTab === 2) {
            this.logsPane()
          } else {
            this.helpPane()
          }
        }
        .width('100%')
        .constraintSize({ maxWidth: 780 })
        .padding({ left: 16, right: 16, bottom: 28 })
      }
      .width('100%')
      .layoutWeight(1)
      .align(Alignment.Top)
      .backgroundColor(COLOR_BG)
    }
    .width('100%')
    .height('100%')
    .backgroundColor(COLOR_BG)
    .justifyContent(FlexAlign.Start)
    .alignItems(HorizontalAlign.Center)
  }

  @Builder
  header() {
    Row({ space: 12 }) {
      Text('✓')
        .fontSize(22)
        .fontWeight(FontWeight.Bold)
        .fontColor('#FFFFFF')
        .textAlign(TextAlign.Center)
        .width(42)
        .height(42)
        .backgroundColor(COLOR_BLUE)
        .borderRadius(12)
      Column({ space: 2 }) {
        Text('重庆交通大学网络看门狗')
          .fontSize(18)
          .fontWeight(FontWeight.Bold)
          .fontColor(COLOR_INK)
        Text('鸿蒙版 · 账号设置与自动重连')
          .fontSize(11)
          .fontColor(COLOR_MUTED)
      }
      .alignItems(HorizontalAlign.Start)
      .layoutWeight(1)
      Row({ space: 6 }) {
        Circle({ width: 8, height: 8 })
          .fill(this.statusColor())
        Text(this.statusTitle())
          .fontSize(12)
          .fontWeight(FontWeight.Medium)
          .fontColor(this.statusColor())
      }
      .padding({ left: 12, right: 12, top: 7, bottom: 7 })
      .backgroundColor(this.statusBg())
      .borderRadius(18)
    }
    .width('100%')
    .padding({ top: 18, bottom: 16 })
  }

  @Builder
  tabBar() {
    Row({ space: 4 }) {
      this.tabItem('状态', 0)
      this.tabItem('账号设置', 1)
      this.tabItem('断线日志', 2)
      this.tabItem('使用帮助', 3)
    }
    .width('100%')
    .padding(5)
    .backgroundColor(COLOR_CARD)
    .borderRadius(12)
  }

  @Builder
  tabItem(title: string, index: number) {
    Text(title)
      .fontSize(13)
      .fontWeight(this.selectedTab === index ? FontWeight.Bold : FontWeight.Medium)
      .fontColor(this.selectedTab === index ? '#FFFFFF' : COLOR_MUTED)
      .textAlign(TextAlign.Center)
      .padding({ top: 9, bottom: 9 })
      .layoutWeight(1)
      .backgroundColor(this.selectedTab === index ? COLOR_BLUE : '#00000000')
      .borderRadius(8)
      .onClick(() => {
        this.selectedTab = index;
        if (index === 2) {
          this.refreshLogs();
        }
      })
  }

  @Builder
  metricCard(title: string, value: string) {
    Column({ space: 4 }) {
      Text(title)
        .fontSize(10)
        .fontColor(COLOR_MUTED)
      Text(value)
        .fontSize(13)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)
        .maxLines(1)
        .textOverflow({ overflow: TextOverflow.Ellipsis })
    }
    .alignItems(HorizontalAlign.Start)
    .padding({ left: 12, right: 12, top: 10, bottom: 10 })
    .backgroundColor(COLOR_CARD)
    .borderRadius(10)
    .border({ width: 1, color: COLOR_STROKE })
    .layoutWeight(1)
  }

  @Builder
  fieldLabel(text: string) {
    Text(text)
      .fontSize(12)
      .fontWeight(FontWeight.Medium)
      .fontColor(COLOR_INK)
      .width('100%')
      .textAlign(TextAlign.Start)
  }

  @Builder
  statusPane() {
    Column({ space: 14 }) {
      Column({ space: 12 }) {
        Row({ space: 8 }) {
          Circle({ width: 10, height: 10 })
            .fill(this.statusColor())
          Text(this.statusTitle())
            .fontSize(22)
            .fontWeight(FontWeight.Bold)
            .fontColor(this.statusColor())
          Blank()
          Text(this.running ? '后台监控中' : '未运行')
            .fontSize(12)
            .fontColor(COLOR_MUTED)
        }
        .width('100%')

        Text(this.detail)
          .fontSize(13)
          .fontColor(COLOR_MUTED)
          .width('100%')
          .textAlign(TextAlign.Start)

        if (this.bgMessage.length > 0) {
          Text(this.bgMessage)
            .fontSize(11)
            .fontColor('#C26A00')
            .width('100%')
            .textAlign(TextAlign.Start)
        }

        Row({ space: 10 }) {
          this.metricCard('本机 IP', this.localIp.length > 0 ? this.localIp : '—')
          this.metricCard('接入方式', this.linkLabel)
        }
        .width('100%')

        Row({ space: 10 }) {
          this.metricCard('最近检测', this.lastCheck)
          this.metricCard('最近恢复', this.lastRecover)
        }
        .width('100%')

        Text('累计自动恢复 ' + String(this.recoveries) + ' 次')
          .fontSize(12)
          .fontColor(COLOR_MUTED)
          .width('100%')
          .textAlign(TextAlign.Start)

        Row({ space: 10 }) {
          Button(this.running ? '停止看门狗' : '启动看门狗', { type: ButtonType.Capsule })
            .fontSize(14)
            .fontWeight(FontWeight.Medium)
            .fontColor('#FFFFFF')
            .backgroundColor(this.running ? '#D9363E' : COLOR_BLUE)
            .height(44)
            .layoutWeight(1)
            .onClick(() => {
              if (this.running) {
                this.stopWatchdog();
              } else {
                this.saveAndStart();
              }
            })
          Button('立即重连', { type: ButtonType.Capsule })
            .fontSize(14)
            .fontColor(COLOR_BLUE)
            .backgroundColor('#EAF1FD')
            .height(44)
            .layoutWeight(1)
            .onClick(() => {
              this.recoverNow();
            })
        }
        .width('100%')

        Button('打开门户网页', { type: ButtonType.Capsule })
          .fontSize(13)
          .fontColor(COLOR_BLUE)
          .backgroundColor('#F1F5FB')
          .height(40)
          .width('100%')
          .onClick(() => {
            this.openPortal();
          })
      }
      .width('100%')
      .padding(16)
      .backgroundColor(COLOR_CARD)
      .borderRadius(14)
      .border({ width: 1, color: COLOR_STROKE })
    }
    .width('100%')
    .margin({ top: 14 })
  }

  @Builder
  settingsPane() {
    Column({ space: 14 }) {
      Column({ space: 14 }) {
        Text('账号设置')
          .fontSize(20)
          .fontWeight(FontWeight.Bold)
          .fontColor(COLOR_INK)
          .width('100%')
          .textAlign(TextAlign.Start)
        Text('保存后立即生效。程序每 5 秒检查网络，运营商断开后自动重连。')
          .fontSize(12)
          .fontColor(COLOR_MUTED)
          .width('100%')
          .textAlign(TextAlign.Start)

        this.fieldLabel('校园网账号')
        TextInput({ placeholder: '教工号或学号', text: this.account })
          .type(InputType.Normal)
          .height(44)
          .fontSize(14)
          .backgroundColor('#F8FAFD')
          .borderRadius(8)
          .onChange((value: string) => {
            this.account = value;
          })

        this.fieldLabel('密码')
        TextInput({ placeholder: '初始密码为身份证后6位', text: this.password })
          .type(InputType.Password)
          .height(44)
          .fontSize(14)
          .backgroundColor('#F8FAFD')
          .borderRadius(8)
          .onChange((value: string) => {
            this.password = value;
          })

        this.fieldLabel('运营商')
        Row({ space: 8 }) {
          ForEach(ISP_OPTIONS, (item: IspOption) => {
            Text(item.title)
              .fontSize(13)
              .fontWeight(FontWeight.Medium)
              .fontColor(this.isp === item.code ? '#FFFFFF' : COLOR_MUTED)
              .textAlign(TextAlign.Center)
              .padding({ top: 8, bottom: 8 })
              .layoutWeight(1)
              .backgroundColor(this.isp === item.code ? COLOR_BLUE : '#F8FAFD')
              .borderRadius(8)
              .border({ width: 1, color: this.isp === item.code ? COLOR_BLUE : COLOR_STROKE })
              .onClick(() => {
                this.isp = item.code;
              })
          }, (item: IspOption) => item.code)
        }
        .width('100%')

        if (this.formMessage.length > 0) {
          Text(this.formMessage)
            .fontSize(12)
            .fontColor('#D9363E')
            .width('100%')
            .textAlign(TextAlign.Start)
        }

        Button('保存并启动看门狗', { type: ButtonType.Capsule })
          .fontSize(14)
          .fontWeight(FontWeight.Medium)
          .fontColor('#FFFFFF')
          .backgroundColor(COLOR_BLUE)
          .height(44)
          .width('100%')
          .onClick(() => {
            this.saveAndStart();
          })
      }
      .width('100%')
      .padding(16)
      .backgroundColor(COLOR_CARD)
      .borderRadius(14)
      .border({ width: 1, color: COLOR_STROKE })

      Text('账号密码只保存在本机应用沙箱中，不会上传。断线日志默认自动记录。')
        .fontSize(11)
        .fontColor(COLOR_MUTED)
        .width('100%')
        .textAlign(TextAlign.Start)
    }
    .width('100%')
    .margin({ top: 14 })
  }

  @Builder
  logsPane() {
    Column({ space: 12 }) {
      Row() {
        Column({ space: 4 }) {
          Text('断线日志')
            .fontSize(20)
            .fontWeight(FontWeight.Bold)
            .fontColor(COLOR_INK)
          Text('仅记录运营商主动断开连接的事件；你自己断网或停止看门狗不会记录。')
            .fontSize(12)
            .fontColor(COLOR_MUTED)
        }
        .alignItems(HorizontalAlign.Start)
        .layoutWeight(1)
        Button('刷新', { type: ButtonType.Capsule })
          .fontSize(12)
          .fontColor(COLOR_BLUE)
          .backgroundColor('#EAF1FD')
          .height(34)
          .onClick(() => {
            this.refreshLogs();
          })
      }
      .width('100%')

      Column() {
        Row() {
          Text('时间').width('42%')
          Text('事件').layoutWeight(1)
        }
        .fontSize(11)
        .fontWeight(FontWeight.Medium)
        .fontColor(COLOR_MUTED)
        .padding({ left: 12, right: 12, top: 10, bottom: 10 })
        .backgroundColor('#F2F6FC')

        if (this.logs.length === 0) {
          Column({ space: 8 }) {
            Text('暂无运营商主动断线记录')
              .fontSize(13)
              .fontColor(COLOR_MUTED)
          }
          .width('100%')
          .padding({ top: 40, bottom: 40 })
        } else {
          Scroll() {
            Column() {
              ForEach(this.logs, (item: LogEntry) => {
                Column({ space: 5 }) {
                  Row() {
                    Text(item.time)
                      .fontSize(11)
                      .fontColor(COLOR_MUTED)
                      .width('42%')
                    Text(item.detail)
                      .fontSize(12)
                      .fontColor(COLOR_INK)
                      .layoutWeight(1)
                  }
                  .width('100%')
                  .alignItems(VerticalAlign.Top)
                  Divider().color(COLOR_STROKE)
                }
                .padding({ left: 12, right: 12, top: 10, bottom: 4 })
              }, (item: LogEntry) => item.key)
            }
            .width('100%')
          }
          .height(340)
          .width('100%')
        }
      }
      .width('100%')
      .backgroundColor(COLOR_CARD)
      .borderRadius(12)
      .border({ width: 1, color: COLOR_STROKE })
      .clip(true)

      Text('日志文件：' + (this.logPath.length > 0 ? this.logPath : '应用沙箱文件目录/disconnect_events.log'))
        .fontSize(10)
        .fontColor(COLOR_MUTED)
        .width('100%')
        .textAlign(TextAlign.Start)
    }
    .width('100%')
    .margin({ top: 14 })
  }

  @Builder
  helpCard(title: string, text: string) {
    Column({ space: 5 }) {
      Text(title)
        .fontSize(14)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)
        .width('100%')
        .textAlign(TextAlign.Start)
      Text(text)
        .fontSize(12)
        .fontColor(COLOR_MUTED)
        .width('100%')
        .textAlign(TextAlign.Start)
        .lineHeight(18)
    }
    .width('100%')
    .padding(14)
    .backgroundColor(COLOR_CARD)
    .borderRadius(12)
    .border({ width: 1, color: COLOR_STROKE })
  }

  @Builder
  helpPane() {
    Column({ space: 12 }) {
      Text('使用帮助')
        .fontSize(20)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)
        .width('100%')
        .textAlign(TextAlign.Start)

      this.helpCard('自动重连', '每 5 秒检查一次网络是否畅通。掉线时先查询门户在线状态，仅在假死会话或会话冲突时注销，然后自动尝试动态 AC 候选完成登录。')
      this.helpCard('后台运行', '点击「保存并启动看门狗」后申请长时任务，尽量保持后台轮询；请在系统设置中允许通知，避免长时任务通知被关闭。若系统省电策略回收应用，重新打开即可继续运行。')
      this.helpCard('断线日志', '默认自动记录运营商主动断线事件，仅保存在应用沙箱内，不包含账号密码。')
      Column({ space: 5 }) {
        Text('项目主页')
          .fontSize(14)
          .fontWeight(FontWeight.Bold)
          .fontColor(COLOR_INK)
          .width('100%')
          .textAlign(TextAlign.Start)
        Text('github.com/zyjdmmm/CQJTU-Net-Watchdog')
          .fontSize(12)
          .fontColor(COLOR_BLUE)
          .width('100%')
          .textAlign(TextAlign.Start)
          .onClick(() => {
            this.openProject();
          })
      }
      .width('100%')
      .padding(14)
      .backgroundColor(COLOR_CARD)
      .borderRadius(12)
      .border({ width: 1, color: COLOR_STROKE })
    }
    .width('100%')
    .margin({ top: 14 })
  }
}