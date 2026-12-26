import { connection } from '@kit.NetworkKit';
import { rcp } from '@kit.RemoteCommunicationKit';
import { util } from '@kit.ArkTS';

export const PORTAL_HOST: string = '172.19.7.17';
export const PORTAL_URL: string = 'http://172.19.7.17/';
export const PROBE_204_URL: string = 'http://connect.rom.miui.com/generate_204';
export const LOGIN_ENDPOINT: string = 'http://172.19.7.17:801/eportal/portal/login';
export const LOGOUT_ENDPOINT: string = 'http://172.19.7.17:801/eportal/portal/logout';
export const BAIDU_URL: string = 'https://www.baidu.com/';
export const PROJECT_URL: string = 'https://github.com/zyjdmmm/CQJTU-Net-Watchdog';
export const LEGACY_WIFI_AC_IP: string = '172.30.20.254';
export const LEGACY_WIFI_AC_NAME: string = 'Ruijie_Ac_e7b008';

const USER_AGENT: string =
  'Mozilla/5.0 (Linux; Android 14; HarmonyOS) AppleWebKit/537.36 (KHTML, like Gecko) ' +
  'Chrome/131.0.0.0 Mobile Safari/537.36';
const LOGIN_UA: string = USER_AGENT + '|sw:390|sh:844|dpr:3.000000';

export enum Isp {
  Telecom = 'telecom',
  Cmcc = 'cmcc',
  Unicom = 'unicom',
  Campus = 'campus'
}

export interface IspOption {
  code: string;
  title: string;
}

export const ISP_OPTIONS: IspOption[] = [
  { code: Isp.Telecom, title: '电信' },
  { code: Isp.Cmcc, title: '移动' },
  { code: Isp.Unicom, title: '联通' },
  { code: Isp.Campus, title: '校园网' }
];

export function ispTitle(code: string): string {
  for (let i = 0; i < ISP_OPTIONS.length; i++) {
    if (ISP_OPTIONS[i].code === code) {
      return ISP_OPTIONS[i].title;
    }
  }
  return '电信';
}

export function ispSuffix(code: string): string {
  if (code === Isp.Cmcc) {
    return '@cmcc';
  }
  if (code === Isp.Unicom) {
    return '@unicom';
  }
  if (code === Isp.Campus) {
    return '';
  }
  return '@telecom';
}

export function normalizeIsp(raw: string): string {
  const value = raw.trim().toLowerCase().replace(/^@+/, '');
  if (value === 'cmcc' || value === '移动') {
    return Isp.Cmcc;
  }
  if (value === 'unicom' || value === 'cu' || value === '联通') {
    return Isp.Unicom;
  }
  if (value === 'campus' || value === 'none' || value === 'default' || value === '校园网' || value === '无后缀') {
    return Isp.Campus;
  }
  return Isp.Telecom;
}

export interface PortalConfig {
  account: string;
  password: string;
  isp: string;
}

export interface LocalNetworkInfo {
  ip: string;
  interfaceName: string;
  wireless: boolean;
  hasPhysicalLink: boolean;
}

export interface PortalContext {
  acIp: string;
  acName: string;
  userIp: string;
  source: string;
}

export interface PortalProbe {
  context: PortalContext;
  probeStatus: number;
  portalStatus: number;
}

export interface LightProbe {
  online: boolean;
  portal: boolean;
}

const PORTAL_MARKERS: string[] = [
  '172.19.7.17', 'a79.htm', 'wlanacip', 'wlanacname', 'wlanuserip',
  'drcom', 'eportal', 'portal/login'
];

export interface ChkStatus {
  parsed: boolean;
  online: boolean;
  result: number;
  ip: string;
  account: string;
}

export interface PortalResponse {
  statusCode: number;
  body: string;
  conflict: boolean;
}

export interface AcCandidate {
  acIp: string;
  acName: string;
  source: string;
}

interface RawHttpResult {
  status: number;
  location: string;
  body: string;
}

interface ChkJson {
  result?: Object;
  uid?: Object;
  v4ip?: Object;
  v46ip?: Object;
}

function sleep(ms: number): Promise<void> {
  return new Promise<void>((resolve: () => void) => {
    setTimeout(resolve, ms);
  });
}

function decodePercent(raw: string): string {
  let s = raw.replace(/\+/g, ' ');
  s = s.replace(/&amp;/g, '&');
  s = s.replace(/\\\//g, '/');
  s = s.replace(/\\u0026/g, '&');
  try {
    return decodeURIComponent(s);
  } catch (e) {
    return s;
  }
}

function safeDecode(raw: string): string {
  try {
    return decodeURIComponent(raw);
  } catch (e) {
    return raw;
  }
}

export function enc(value: string): string {
  const encoded = encodeURIComponent(value);
  let out = '';
  const extra = "!'()*";
  for (let i = 0; i < encoded.length; i++) {
    const ch = encoded.charAt(i);
    if (extra.indexOf(ch) >= 0) {
      out += '%' + ch.charCodeAt(0).toString(16).toUpperCase();
    } else {
      out += ch;
    }
  }
  return out;
}

function query(params: string[][]): string {
  const parts: string[] = [];
  for (let i = 0; i < params.length; i++) {
    parts.push(enc(params[i][0]) + '=' + enc(params[i][1]));
  }
  return parts.join('&');
}

export function isValidIPv4(ip: string): boolean {
  const parts = ip.trim().split('.');
  if (parts.length !== 4) {
    return false;
  }
  for (let i = 0; i < 4; i++) {
    if (!/^\d{1,3}$/.test(parts[i])) {
      return false;
    }
    const n = Number(parts[i]);
    if (n < 0 || n > 255) {
      return false;
    }
  }
  return ip !== '0.0.0.0';
}

export function isUsableIP(ip: string): boolean {
  if (!isValidIPv4(ip)) {
    return false;
  }
  const parts = ip.split('.');
  const a = Number(parts[0]);
  const b = Number(parts[1]);
  if (a === 0 || a === 127 || a === 169 || a === 224 || a === 255) {
    return false;
  }
  if (a === 198 && (b === 18 || b === 19)) {
    return false;
  }
  if (a === 100 && b >= 64 && b <= 127) {
    return false;
  }
  return true;
}

function toText(value: Object | undefined): string {
  if (value === undefined || value === null) {
    return '';
  }
  return String(value).trim();
}

function toInt(value: Object | undefined): number {
  if (value === undefined || value === null) {
    return -1;
  }
  if (typeof value === 'number') {
    return value as number;
  }
  const parsed = parseInt(String(value), 10);
  return isNaN(parsed) ? -1 : parsed;
}

function scanPortalText(raw: string, out: PortalContext): void {
  if (raw.length === 0) {
    return;
  }
  const text = decodePercent(raw);
  const patterns: string[] = [
    "(wlanacip|wlanacname|wlanuserip)[\"']?\\s*[:=]\\s*[\"']?([^&\"'\\s<>?#\\\\,;]+)",
    "<input\\b[^>]*\\bname\\s*=\\s*[\"']?(wlanacip|wlanacname|wlanuserip)[\"']?[^>]*\\bvalue\\s*=\\s*[\"']?([^\"'\\s>]+)"
  ];
  for (let p = 0; p < patterns.length; p++) {
    const regex = new RegExp(patterns[p], 'gi');
    let match: RegExpExecArray | null = regex.exec(text);
    while (match !== null) {
      if (match.length >= 3) {
        const key = match[1].toLowerCase();
        const value = decodePercent(match[2]).trim();
        if (value.length > 0) {
          if (key === 'wlanacip' && out.acIp.length === 0) {
            out.acIp = value;
          } else if (key === 'wlanacname' && out.acName.length === 0) {
            out.acName = value;
          } else if (key === 'wlanuserip' && out.userIp.length === 0) {
            out.userIp = value;
          }
        }
      }
      match = regex.exec(text);
    }
  }
}

function sanitizeContext(ctx: PortalContext): PortalContext {
  let acIp = ctx.acIp;
  let acName = ctx.acName;
  let userIp = ctx.userIp;
  let source = ctx.source;
  if (!isValidIPv4(acIp)) {
    acIp = '';
  }
  if (!isValidIPv4(userIp)) {
    userIp = '';
  }
  const bad = '<>"\'\\';
  for (let i = 0; i < acName.length; i++) {
    if (bad.indexOf(acName.charAt(i)) >= 0 || /\s/.test(acName.charAt(i))) {
      acName = acName.substring(0, i);
      break;
    }
  }
  if (acName.length > 128) {
    acName = acName.substring(0, 128);
  }
  return { acIp: acIp, acName: acName, userIp: userIp, source: source };
}

export function extractPortalContext(location: string, body: string): PortalContext {
  let out: PortalContext = { acIp: '', acName: '', userIp: '', source: '' };
  if (location.length > 0) {
    scanPortalText(location, out);
    if (out.acIp.length > 0 || out.acName.length > 0 || out.userIp.length > 0) {
      out.source = 'location';
    }
  }
  if (body.length > 0) {
    let bodyCtx: PortalContext = { acIp: '', acName: '', userIp: '', source: '' };
    scanPortalText(body, bodyCtx);
    if (out.acIp.length === 0) {
      out.acIp = bodyCtx.acIp;
    }
    if (out.acName.length === 0) {
      out.acName = bodyCtx.acName;
    }
    if (out.userIp.length === 0) {
      out.userIp = bodyCtx.userIp;
    }
    if (out.source.length === 0 && (out.acIp.length > 0 || out.acName.length > 0 || out.userIp.length > 0)) {
      out.source = 'body';
    }
  }
  return sanitizeContext(out);
}

function mergeContext(dst: PortalContext, src: PortalContext, prefix: string): void {
  let took = false;
  if (dst.acIp.length === 0 && src.acIp.length > 0) {
    dst.acIp = src.acIp;
    took = true;
  }
  if (dst.acName.length === 0 && src.acName.length > 0) {
    dst.acName = src.acName;
    took = true;
  }
  if (dst.userIp.length === 0 && src.userIp.length > 0) {
    dst.userIp = src.userIp;
    took = true;
  }
  if (took && dst.source.length === 0) {
    dst.source = prefix + '_' + (src.source.length > 0 ? src.source : 'body');
  }
}

export function buildAcCandidates(context: PortalContext, wireless: boolean): AcCandidate[] {
  const out: AcCandidate[] = [];
  const seen = new Set<string>();

  const add = (ip: string, name: string, source: string): void => {
    const i = ip.trim();
    const n = name.trim();
    if (i.length === 0 && n.length === 0 && source !== 'empty') {
      return;
    }
    const key = i + '\n' + n;
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    out.push({ acIp: i, acName: n, source: source });
  };

  add(context.acIp, context.acName, 'portal');
  add('', '', 'empty');
  if (wireless) {
    add(LEGACY_WIFI_AC_IP, LEGACY_WIFI_AC_NAME, 'legacy_wifi');
  }
  return out;
}

export function manualPageURL(ip: string, acIp: string, acName: string): string {
  return 'http://' + PORTAL_HOST + '/a79.htm?wlanuserip=' + enc(ip.trim()) +
    '&wlanacip=' + enc(acIp.trim()) + '&wlanacname=' + enc(acName.trim());
}

export function buildLogoutURL(ip: string): string {
  const params: string[][] = [
    ['callback', 'dr' + String(Math.floor(Math.random() * 999) + 1001)],
    ['login_method', '1'],
    ['user_account', 'drcom'],
    ['user_password', '123'],
    ['ac_logout', '1'],
    ['register_mode', '1'],
    ['wlan_user_ip', ip],
    ['wlan_user_ipv6', ''],
    ['wlan_vlan_id', '1'],
    ['wlan_user_mac', '000000000000'],
    ['wlan_ac_ip', ''],
    ['wlan_ac_name', ''],
    ['jsVersion', '4.2.2'],
    ['v', String(Math.floor(Math.random() * 9500) + 500)],
    ['lang', 'zh']
  ];
  return LOGOUT_ENDPOINT + '?' + query(params);
}

export function buildLoginURL(config: PortalConfig, ip: string, acIp: string, acName: string): string {
  const account = config.account.trim();
  if (account.length === 0 || config.password.length === 0 || ip.length === 0) {
    return '';
  }
  const params: string[][] = [
    ['callback', 'dr1006'],
    ['login_method', '1'],
    ['user_account', ',0,' + account + ispSuffix(config.isp)],
    ['user_password', config.password],
    ['wlan_user_ip', ip],
    ['wlan_user_ipv6', ''],
    ['wlan_user_mac', '000000000000'],
    ['wlan_vlan_id', '0'],
    ['wlan_ac_ip', acIp.trim()],
    ['wlan_ac_name', acName.trim()],
    ['mac_type', '0'],
    ['UA', LOGIN_UA],
    ['jsVersion', '4.2.2'],
    ['terminal_type', '1'],
    ['lang', 'zh-cn'],
    ['v', String(Math.floor(Math.random() * 9500) + 500)],
    ['lang', 'zh']
  ];
  return LOGIN_ENDPOINT + '?' + query(params);
}

export function redactURL(url: string): string {
  let s = url.replace(new RegExp('(user_password|password|upass)=([^&]*)', 'gi'), '$1=***');
  s = s.replace(new RegExp('(user_account)=([^&]*)', 'gi'), '$1=***');
  return s;
}

export function parseChkstatus(body: string): ChkStatus {
  const out: ChkStatus = { parsed: false, online: false, result: -1, ip: '', account: '' };
  const start = body.indexOf('{');
  const end = body.lastIndexOf('}');
  if (start < 0 || end <= start) {
    return out;
  }
  try {
    const obj = JSON.parse(body.substring(start, end + 1)) as ChkJson;
    out.parsed = true;
    if (obj.result !== undefined) {
      out.result = toInt(obj.result);
    }
    if (obj.uid !== undefined) {
      out.account = toText(obj.uid);
    }
    let ip = '';
    if (obj.v4ip !== undefined) {
      ip = toText(obj.v4ip);
    }
    if (ip.length === 0 || ip === '0.0.0.0') {
      if (obj.v46ip !== undefined) {
        ip = toText(obj.v46ip);
      }
    }
    if (!isValidIPv4(ip)) {
      ip = '';
    }
    out.ip = ip;
    out.online = out.result === 1 && (out.account.length > 0 || out.ip.length > 0);
  } catch (e) {
    return out;
  }
  return out;
}

function parseResultCode(body: string): number {
  const start = body.indexOf('{');
  const end = body.lastIndexOf('}');
  if (start < 0 || end <= start) {
    return -1;
  }
  try {
    const obj = JSON.parse(body.substring(start, end + 1)) as ChkJson;
    return toInt(obj.result);
  } catch (e) {
    return -1;
  }
}

function isConflictBody(body: string): boolean {
  const text = body.toLowerCase();
  const markers: string[] = [
    '已在线', '已经在线', '在线中', '会话冲突', '重复登录',
    'already online', 'session conflict', 'multiple login',
    'account online', 'max online'
  ];
  for (let i = 0; i < markers.length; i++) {
    if (text.indexOf(markers[i]) >= 0) {
      return true;
    }
  }
  return false;
}

export function bodyToString(resp: rcp.Response): string {
  try {
    if (!resp.body) {
      return '';
    }
    const decoder = util.TextDecoder.create('utf-8');
    return decoder.decodeToString(new Uint8Array(resp.body));
  } catch (e) {
    return '';
  }
}

export class PortalClient {
  private static session: rcp.Session | null = null;
  private static lightSession: rcp.Session | null = null;

  private static getSession(): rcp.Session {
    if (PortalClient.session === null) {
      const config: rcp.SessionConfiguration = {
        requestConfiguration: {
          transfer: {
            autoRedirect: false,
            timeout: {
              connectMs: 5000,
              transferMs: 8000
            }
          },
          proxy: 'no-proxy'
        }
      };
      PortalClient.session = rcp.createSession(config);
    }
    return PortalClient.session;
  }

  private static getLightSession(): rcp.Session {
    if (PortalClient.lightSession === null) {
      const config: rcp.SessionConfiguration = {
        requestConfiguration: {
          transfer: {
            autoRedirect: false,
            timeout: {
              connectMs: 1800,
              transferMs: 2500
            }
          },
          proxy: 'no-proxy'
        }
      };
      PortalClient.lightSession = rcp.createSession(config);
    }
    return PortalClient.lightSession;
  }

  private static buildRequest(url: string, referer: string = ''): rcp.Request {
    const headers: rcp.RequestHeaders = {
      'User-Agent': USER_AGENT,
      'Accept': '*/*'
    };
    if (referer.length > 0) {
      headers['Referer'] = referer;
    }
    return new rcp.Request(url, 'GET', headers);
  }

  static async fetchNoRedirect(url: string, referer: string = ''): Promise<RawHttpResult> {
    const empty: RawHttpResult = { status: 0, location: '', body: '' };
    try {
      const resp = await PortalClient.getSession().fetch(PortalClient.buildRequest(url, referer));
      const locRaw = resp.headers['location'];
      let location = '';
      if (typeof locRaw === 'string') {
        location = locRaw;
      } else if (Array.isArray(locRaw)) {
        const arr = locRaw as string[];
        if (arr.length > 0) {
          location = arr[0];
        }
      }
      return { status: resp.statusCode, location: location, body: bodyToString(resp) };
    } catch (e) {
      return empty;
    }
  }

  static async probeOnlineLight(): Promise<LightProbe> {
    const result: LightProbe = { online: false, portal: false };
    try {
      const resp = await PortalClient.getLightSession().fetch(PortalClient.buildRequest(PROBE_204_URL));
      result.online = resp.statusCode === 204;
      if (!result.online) {
        const locRaw = resp.headers['location'];
        let location = '';
        if (typeof locRaw === 'string') {
          location = locRaw;
        } else if (Array.isArray(locRaw)) {
          const arr = locRaw as string[];
          if (arr.length > 0) {
            location = arr[0];
          }
        }
        const text = (location + '\n' + bodyToString(resp)).toLowerCase();
        for (let i = 0; i < PORTAL_MARKERS.length; i++) {
          if (text.indexOf(PORTAL_MARKERS[i]) >= 0) {
            result.portal = true;
            break;
          }
        }
      }
    } catch (e) {
      return result;
    }
    return result;
  }

  static async checkBaiduOnline(): Promise<boolean> {
    try {
      const resp = await PortalClient.getSession().fetch(PortalClient.buildRequest(BAIDU_URL));
      if (resp.statusCode !== 200) {
        return false;
      }
      const text = bodyToString(resp).toLowerCase();
      return text.indexOf('baidu') >= 0;
    } catch (e) {
      return false;
    }
  }

  static async checkOnline(): Promise<boolean> {
    const first = await PortalClient.probeOnlineLight();
    if (first.online) {
      return true;
    }
    await sleep(600);
    const second = await PortalClient.probeOnlineLight();
    if (second.online) {
      return true;
    }
    if (first.portal && second.portal) {
      return false;
    }
    return await PortalClient.checkBaiduOnline();
  }

  static async verifyOnlineAfterLogin(timeoutMs: number): Promise<boolean> {
    const deadline = Date.now() + Math.max(600, timeoutMs);
    let hadNonPortalFailure = false;
    while (true) {
      const probe = await PortalClient.probeOnlineLight();
      if (probe.online) {
        return true;
      }
      if (!probe.portal) {
        hadNonPortalFailure = true;
      }
      const remaining = deadline - Date.now();
      if (remaining <= 50) {
        break;
      }
      await sleep(Math.min(550, remaining));
    }
    if (hadNonPortalFailure && timeoutMs >= 3000) {
      return await PortalClient.checkBaiduOnline();
    }
    return false;
  }

  static async logout(ip: string): Promise<boolean> {
    const url = buildLogoutURL(ip);
    const res = await PortalClient.fetchNoRedirect(url, PORTAL_URL);
    return res.status === 200;
  }

  static async queryChkstatus(): Promise<ChkStatus> {
    const url = 'http://' + PORTAL_HOST + '/drcom/chkstatus?callback=dr1001&v=' +
      String(Math.floor(Math.random() * 9000) + 1000) + '&lang=zh';
    const res = await PortalClient.fetchNoRedirect(url);
    if (res.status !== 200 || res.body.length === 0) {
      return { parsed: false, online: false, result: -1, ip: '', account: '' };
    }
    return parseChkstatus(res.body);
  }

  static async probePortalContext(): Promise<PortalProbe> {
    const p204 = await PortalClient.fetchNoRedirect(PROBE_204_URL);
    const c1 = extractPortalContext(p204.location, p204.body);
    const root = await PortalClient.fetchNoRedirect(PORTAL_URL);
    const c2 = extractPortalContext(root.location, root.body);
    const ctx: PortalContext = { acIp: '', acName: '', userIp: '', source: '' };
    mergeContext(ctx, c1, 'probe');
    mergeContext(ctx, c2, 'portal');
    return { context: ctx, probeStatus: p204.status, portalStatus: root.status };
  }

  static async login(config: PortalConfig, ip: string, acIp: string, acName: string): Promise<PortalResponse> {
    const url = buildLoginURL(config, ip, acIp, acName);
    if (url.length === 0) {
      return { statusCode: 0, body: '', conflict: false };
    }
    const referer = manualPageURL(ip, acIp, acName);
    try {
      const resp = await PortalClient.getSession().fetch(PortalClient.buildRequest(url, referer));
      const body = bodyToString(resp);
      return { statusCode: resp.statusCode, body: body, conflict: isConflictBody(body) };
    } catch (e) {
      return { statusCode: 0, body: '', conflict: false };
    }
  }

  static async recover(config: PortalConfig): Promise<boolean> {
    const info = await PortalClient.localNetworkInfo();
    if (!info.hasPhysicalLink) {
      return false;
    }
    const ip = info.ip;
    const chk = await PortalClient.queryChkstatus();
    let probe = await PortalClient.probePortalContext();
    let loggedOut = false;
    const fakeOnline = chk.parsed && chk.online;
    if (fakeOnline) {
      await PortalClient.logout(ip);
      loggedOut = true;
      await sleep(400);
      probe = await PortalClient.probePortalContext();
    }

    const candidates = buildAcCandidates(probe.context, info.wireless);
    const deadline = Date.now() + 25000;
    for (let i = 0; i < candidates.length; i++) {
      if (Date.now() >= deadline) {
        break;
      }
      const candidate = candidates[i];
      let resp = await PortalClient.login(config, ip, candidate.acIp, candidate.acName);
      if (resp.conflict && !loggedOut) {
        await PortalClient.logout(ip);
        loggedOut = true;
        await sleep(400);
        resp = await PortalClient.login(config, ip, candidate.acIp, candidate.acName);
      }
      const verifyFor = Math.min(parseResultCode(resp.body) === 1 ? 4500 : 1000,
        Math.max(500, deadline - Date.now()));
      if (await PortalClient.verifyOnlineAfterLogin(verifyFor)) {
        return true;
      }
    }
    return await PortalClient.checkOnline();
  }

  static async localNetworkInfo(): Promise<LocalNetworkInfo> {
    const empty: LocalNetworkInfo = { ip: '', interfaceName: '', wireless: false, hasPhysicalLink: false };
    try {
      const nets = await connection.getAllNets();
      for (let i = 0; i < nets.length; i++) {
        try {
          const caps = await connection.getNetCapabilities(nets[i]);
          let wifi = false;
          let ethernet = false;
          for (let j = 0; j < caps.bearerTypes.length; j++) {
            if (caps.bearerTypes[j] === 1) {
              wifi = true;
            } else if (caps.bearerTypes[j] === 3) {
              ethernet = true;
            }
          }
          if (!wifi && !ethernet) {
            continue;
          }
          const props = await connection.getConnectionProperties(nets[i]);
          let found = '';
          for (let k = 0; k < props.linkAddresses.length; k++) {
            const addr = props.linkAddresses[k].address.address;
            if (isUsableIP(addr)) {
              found = addr;
              break;
            }
          }
          if (found.length > 0) {
            return {
              ip: found,
              interfaceName: props.interfaceName,
              wireless: wifi,
              hasPhysicalLink: true
            };
          }
        } catch (e) {
          // try next network handle
        }
      }
    } catch (e) {
      return empty;
    }
    return empty;
  }
}

export const SLEEP_MS: number = 5000;
export { safeDecode, sleep };