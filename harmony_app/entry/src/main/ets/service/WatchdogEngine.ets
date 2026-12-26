import { common, Want, wantAgent } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { backgroundTaskManager } from '@kit.BackgroundTasksKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import { notificationManager } from '@kit.NotificationKit';
import { preferences } from '@kit.ArkData';
import { hilog } from '@kit.PerformanceAnalysisKit';
import {
  Isp,
  LocalNetworkInfo,
  PortalClient,
  PortalConfig,
  ispTitle,
  normalizeIsp
} from './PortalClient';

export interface LogEntry {
  key: string;
  time: string;
  detail: string;
}

export interface WatchdogSnapshot {
  state: string;
  detail: string;
  localIp: string;
  linkLabel: string;
  lastCheck: number;
  lastRecover: number;
  recoveries: number;
  running: boolean;
  bgMessage: string;
  account: string;
  password: string;
  isp: string;
  logPath: string;
}

export interface ActionResult {
  ok: boolean;
  message: string;
}

const TAG: string = 'CQJTUWatchdog';
const DOMAIN: number = 0x0000;
const LOG_HEADER: string = '# CQJTU Net Watchdog disconnect events (operator-triggered only)\n# format: yyyy-MM-dd HH:mm:ss  detail\n';
const POLL_INTERVAL_MS: number = 5000;

function pad2(n: number): string {
  return n < 10 ? '0' + String(n) : String(n);
}

export function formatTime(ms: number): string {
  if (ms <= 0) {
    return '—';
  }
  const d = new Date(ms);
  return String(d.getFullYear()) + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' +
    pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
}

export function formatClock(ms: number): string {
  if (ms <= 0) {
    return '—';
  }
  const d = new Date(ms);
  return pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
}

export class WatchdogEngine {
  private static instance: WatchdogEngine | null = null;

  static getInstance(): WatchdogEngine {
    if (WatchdogEngine.instance === null) {
      WatchdogEngine.instance = new WatchdogEngine();
    }
    return WatchdogEngine.instance;
  }

  private context: common.UIAbilityContext | null = null;
  private prefs: preferences.Preferences | null = null;
  private loaded: boolean = false;

  private account: string = '';
  private password: string = '';
  private isp: string = Isp.Telecom;
  private wantRunning: boolean = false;

  private state: string = 'stopped';
  private detail: string = '请先填写账号和密码并保存';
  private localIp: string = '';
  private interfaceName: string = '';
  private wireless: boolean = false;
  private lastCheck: number = 0;
  private lastRecover: number = 0;
  private recoveries: number = 0;
  private running: boolean = false;
  private bgRunning: boolean = false;
  private bgMessage: string = '';
  private notificationRequested: boolean = false;
  private notifySeq: number = 0;

  private loopTimer: number = -1;
  private checking: boolean = false;
  private manualWorking: boolean = false;
  private wasOnline: boolean = false;
  private hadOutage: boolean = false;
  private outageLogged: boolean = false;
  private lastManualAt: number = 0;

  attachContext(context: common.UIAbilityContext): void {
    this.context = context;
    if (this.prefs === null) {
      try {
        this.prefs = preferences.getPreferencesSync(context, { name: 'cqjtu_watchdog' });
        this.loadPrefs();
        this.loaded = true;
      } catch (e) {
        const err = e as BusinessError;
        hilog.error(DOMAIN, TAG, 'load preferences failed: %{public}s', err.message);
      }
    }
  }

  private loadPrefs(): void {
    if (this.prefs === null) {
      return;
    }
    try {
      const accountValue = this.prefs.getSync('account', '');
      const passwordValue = this.prefs.getSync('password', '');
      const ispValue = this.prefs.getSync('isp', Isp.Telecom);
      const wantValue = this.prefs.getSync('want_running', false);
      this.account = accountValue as string;
      this.password = passwordValue as string;
      this.isp = normalizeIsp(ispValue as string);
      this.wantRunning = wantValue as boolean;
    } catch (e) {
      this.account = '';
      this.password = '';
      this.isp = Isp.Telecom;
      this.wantRunning = false;
    }
  }

  private savePrefs(): void {
    if (this.prefs === null) {
      return;
    }
    try {
      this.prefs.putSync('account', this.account);
      this.prefs.putSync('password', this.password);
      this.prefs.putSync('isp', this.isp);
      this.prefs.putSync('want_running', this.wantRunning);
      this.prefs.flush().catch((err: BusinessError) => {
        hilog.warn(DOMAIN, TAG, 'flush preferences failed: %{public}s', err.message);
      });
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'save preferences failed: %{public}s', err.message);
    }
  }

  isConfigured(): boolean {
    return this.account.trim().length > 0 && this.password.length > 0;
  }

  private portalConfig(): PortalConfig {
    return { account: this.account.trim(), password: this.password, isp: this.isp };
  }

  private logPath(): string {
    if (this.context === null) {
      return '';
    }
    return this.context.filesDir + '/disconnect_events.log';
  }

  private ensureLogFile(): void {
    const path = this.logPath();
    if (path.length === 0) {
      return;
    }
    try {
      if (!fs.accessSync(path)) {
        const file = fs.openSync(path, fs.OpenMode.READ_WRITE | fs.OpenMode.CREATE);
        fs.writeSync(file.fd, LOG_HEADER);
        fs.closeSync(file);
      }
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'ensure log failed: %{public}s', err.message);
    }
  }

  private appendOutageLog(ip: string): void {
    const path = this.logPath();
    if (path.length === 0) {
      return;
    }
    try {
      this.ensureLogFile();
      const line = formatTime(Date.now()) + '  运营商主动断开连接 · 本机 IP ' + ip + '\n';
      const file = fs.openSync(path, fs.OpenMode.READ_WRITE | fs.OpenMode.CREATE | fs.OpenMode.APPEND);
      fs.writeSync(file.fd, line);
      fs.closeSync(file);
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'append log failed: %{public}s', err.message);
    }
  }

  getLogEntries(): LogEntry[] {
    const entries: LogEntry[] = [];
    const path = this.logPath();
    if (path.length === 0) {
      return entries;
    }
    try {
      this.ensureLogFile();
      if (!fs.accessSync(path)) {
        return entries;
      }
      const text = fs.readTextSync(path);
      const lines = text.split('\n');
      const regex = new RegExp('^(\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2})\\s+(.*)$');
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i].trim();
        if (line.length === 0 || line.startsWith('#')) {
          continue;
        }
        const m = regex.exec(line);
        if (m !== null && m.length >= 3) {
          entries.push({ key: line, time: m[1], detail: m[2] });
        }
      }
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'read log failed: %{public}s', err.message);
    }
    entries.reverse();
    return entries;
  }

  requestNotificationPermission(): void {
    if (this.context === null || this.notificationRequested) {
      return;
    }
    this.notificationRequested = true;
    notificationManager.isNotificationEnabled().then((enabled: boolean) => {
      if (!enabled && this.context !== null) {
        notificationManager.requestEnableNotification(this.context).catch((err: BusinessError) => {
          hilog.info(DOMAIN, TAG, 'notification permission not granted: %{public}d', err.code);
        });
      }
    }).catch((err: BusinessError) => {
      hilog.info(DOMAIN, TAG, 'check notification failed: %{public}d', err.code);
    });
  }

  private notifyUser(title: string, body: string): void {
    this.notifySeq = (this.notifySeq % 1000) + 1;
    const request: notificationManager.NotificationRequest = {
      id: 2000 + this.notifySeq,
      content: {
        notificationContentType: notificationManager.ContentType.NOTIFICATION_CONTENT_BASIC_TEXT,
        normal: {
          title: title,
          text: body
        }
      }
    };
    notificationManager.publish(request).catch((err: BusinessError) => {
      hilog.info(DOMAIN, TAG, 'publish notification failed: %{public}d', err.code);
    });
  }

  private async acquireBackgroundTask(): Promise<void> {
    if (this.context === null || this.bgRunning) {
      return;
    }
    try {
      const ctx = this.context;
      const wants: Want[] = [{
        bundleName: ctx.abilityInfo.bundleName,
        abilityName: ctx.abilityInfo.name
      }];
      const wantAgentInfo: wantAgent.WantAgentInfo = {
        wants: wants,
        actionType: wantAgent.OperationType.START_ABILITY,
        requestCode: 0,
        actionFlags: [wantAgent.WantAgentFlags.UPDATE_PRESENT_FLAG]
      };
      const agent = await wantAgent.getWantAgent(wantAgentInfo);
      await backgroundTaskManager.startBackgroundRunning(ctx, backgroundTaskManager.BackgroundMode.DATA_TRANSFER, agent);
      this.bgRunning = true;
      this.bgMessage = '';
      hilog.info(DOMAIN, TAG, 'background continuous task started');
    } catch (e) {
      const err = e as BusinessError;
      this.bgRunning = false;
      this.bgMessage = '后台长时任务申请失败，离开应用后可能无法持续检测（错误码 ' + String(err.code) + '）';
      hilog.warn(DOMAIN, TAG, 'start background task failed: %{public}s', err.message);
    }
  }

  private async releaseBackgroundTask(): Promise<void> {
    if (this.context === null || !this.bgRunning) {
      return;
    }
    try {
      await backgroundTaskManager.stopBackgroundRunning(this.context);
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'stop background task failed: %{public}s', err.message);
    }
    this.bgRunning = false;
  }

  async autoStartIfNeeded(): Promise<void> {
    this.requestNotificationPermission();
    if (this.wantRunning && this.isConfigured()) {
      await this.start();
    } else if (this.isConfigured()) {
      this.state = 'stopped';
      this.detail = '已保存账号，点击「保存并启动」开始运行';
    } else {
      this.state = 'unconfigured';
      this.detail = '请先填写账号和密码并保存';
    }
  }

  async saveAndStart(account: string, password: string, isp: string): Promise<ActionResult> {
    const trimmed = account.trim();
    if (trimmed.length === 0 || password.length === 0) {
      this.state = 'unconfigured';
      this.detail = '账号或密码为空，尚未启动看门狗';
      return { ok: false, message: '请先填写账号（教工号或学号）和密码（初始密码为身份证后 6 位）' };
    }
    this.account = trimmed;
    this.password = password;
    this.isp = normalizeIsp(isp);
    this.savePrefs();
    await this.start();
    return { ok: true, message: '已保存并启动看门狗' };
  }

  async start(): Promise<void> {
    if (!this.isConfigured()) {
      this.state = 'unconfigured';
      this.detail = '账号或密码为空，尚未启动看门狗';
      return;
    }
    this.requestNotificationPermission();
    this.wantRunning = true;
    this.savePrefs();
    this.running = true;
    this.state = 'starting';
    this.detail = '正在检查网络…';
    await this.acquireBackgroundTask();
    this.clearTimer();
    this.scheduleNext(100);
  }

  stop(): void {
    this.lastManualAt = Date.now();
    this.wasOnline = false;
    this.hadOutage = false;
    this.outageLogged = false;
    this.wantRunning = false;
    this.savePrefs();
    this.running = false;
    this.clearTimer();
    this.state = 'stopped';
    this.detail = '看门狗已停止（下次启动不会自动运行）';
    this.releaseBackgroundTask();
  }

  onAbilityDestroy(): void {
    this.running = false;
    this.clearTimer();
    this.releaseBackgroundTask();
  }

  markManualAction(): void {
    this.lastManualAt = Date.now();
  }

  private clearTimer(): void {
    if (this.loopTimer >= 0) {
      clearTimeout(this.loopTimer);
      this.loopTimer = -1;
    }
  }

  private scheduleNext(delayMs: number): void {
    if (!this.running) {
      return;
    }
    this.loopTimer = setTimeout(() => {
      this.checkLoop();
    }, delayMs);
  }

  private async checkLoop(): Promise<void> {
    if (!this.running) {
      return;
    }
    await this.checkOnce();
    if (this.running) {
      this.scheduleNext(POLL_INTERVAL_MS);
    }
  }

  private async checkOnce(): Promise<void> {
    if (this.checking || !this.running) {
      return;
    }
    this.checking = true;
    try {
      const info: LocalNetworkInfo = await PortalClient.localNetworkInfo();
      if (!this.running) {
        return;
      }
      this.localIp = info.ip;
      this.interfaceName = info.interfaceName;
      this.wireless = info.wireless;
      this.lastCheck = Date.now();

      if (!info.hasPhysicalLink) {
        this.wasOnline = false;
        this.hadOutage = false;
        this.outageLogged = false;
        this.state = 'offline';
        this.detail = '未检测到可用校园网 IP，等待网络恢复…';
        return;
      }

      const online = await PortalClient.checkOnline();
      if (!this.running) {
        return;
      }
      if (online) {
        const recovered = this.state === 'recovering' || (this.hadOutage && !this.wasOnline);
        this.state = 'online';
        this.wasOnline = true;
        this.hadOutage = false;
        this.outageLogged = false;
        if (recovered) {
          this.recoveries += 1;
          this.lastRecover = Date.now();
          this.detail = '已自动重连成功（本机 IP ' + info.ip + '）';
          this.notifyUser('网络已恢复', '已自动重连成功（' + info.ip + '）。');
        } else {
          this.detail = '网络畅通，看门狗正在后台监控';
        }
        return;
      }

      if (this.wasOnline) {
        this.recordOutage(info.ip);
      }
      this.wasOnline = false;
      this.hadOutage = true;
      this.state = 'recovering';
      this.detail = '检测到断线，正在自动重连…';

      const ok = await PortalClient.recover(this.portalConfig());
      if (!this.running) {
        return;
      }
      if (ok) {
        const fresh: LocalNetworkInfo = await PortalClient.localNetworkInfo();
        if (fresh.hasPhysicalLink) {
          this.localIp = fresh.ip;
          this.interfaceName = fresh.interfaceName;
          this.wireless = fresh.wireless;
        }
        this.lastCheck = Date.now();
        this.state = 'online';
        this.wasOnline = true;
        this.hadOutage = false;
        this.outageLogged = false;
        this.recoveries += 1;
        this.lastRecover = Date.now();
        this.detail = '已自动重连成功（本机 IP ' + this.localIp + '）';
        this.notifyUser('网络已恢复', '已自动重连成功（' + this.localIp + '）。');
      } else {
        this.state = 'offline';
        this.detail = '自动重连失败，几秒后继续重试';
      }
    } catch (e) {
      const err = e as BusinessError;
      hilog.warn(DOMAIN, TAG, 'check loop error: %{public}s', err.message);
    } finally {
      this.checking = false;
    }
  }

  private recordOutage(ip: string): void {
    if (!this.wasOnline || this.outageLogged) {
      return;
    }
    this.outageLogged = true;
    this.notifyUser('网络已断开', '检测到运营商断开连接（' + ip + '），正在自动重连。');
    if (this.lastManualAt > 0 && Date.now() - this.lastManualAt < 180000) {
      return;
    }
    this.appendOutageLog(ip);
  }

  async forceRecover(): Promise<void> {
    if (!this.isConfigured()) {
      this.detail = '请先填写账号和密码';
      return;
    }
    if (this.manualWorking) {
      return;
    }
    this.manualWorking = true;
    this.lastManualAt = Date.now();
    const wasRunning = this.running;
    this.state = 'recovering';
    this.detail = '正在手动重连…';
    try {
      const info = await PortalClient.localNetworkInfo();
      if (!info.hasPhysicalLink) {
        this.state = wasRunning ? 'offline' : 'stopped';
        this.detail = '未检测到可用校园网 IP，请确认已连接校园网';
        return;
      }
      const ok = await PortalClient.recover(this.portalConfig());
      if (ok) {
        const fresh = await PortalClient.localNetworkInfo();
        if (fresh.hasPhysicalLink) {
          this.localIp = fresh.ip;
          this.interfaceName = fresh.interfaceName;
          this.wireless = fresh.wireless;
        }
        this.lastCheck = Date.now();
        this.recoveries += 1;
        this.lastRecover = Date.now();
        this.state = 'online';
        this.wasOnline = true;
        this.hadOutage = false;
        this.outageLogged = false;
        this.detail = '已手动重连成功（本机 IP ' + this.localIp + '）';
        this.notifyUser('网络已恢复', '手动重连成功（' + this.localIp + '）。');
      } else {
        this.state = wasRunning ? 'offline' : 'stopped';
        this.detail = '手动重连未成功，请确认已连接校园网并检查账号密码';
      }
    } finally {
      this.manualWorking = false;
    }
  }

  getSnapshot(): WatchdogSnapshot {
    let linkLabel = '未连接校园网';
    if (this.localIp.length > 0) {
      const kind = this.wireless ? '无线' : '有线';
      const name = this.interfaceName.length > 0 ? this.interfaceName : 'wlan0';
      linkLabel = kind + ' · ' + name;
    }
    return {
      state: this.state,
      detail: this.detail,
      localIp: this.localIp,
      linkLabel: linkLabel,
      lastCheck: this.lastCheck,
      lastRecover: this.lastRecover,
      recoveries: this.recoveries,
      running: this.running,
      bgMessage: this.bgMessage,
      account: this.account,
      password: this.password,
      isp: this.isp,
      logPath: this.logPath()
    };
  }

  getIspTitle(): string {
    return ispTitle(this.isp);
  }
}