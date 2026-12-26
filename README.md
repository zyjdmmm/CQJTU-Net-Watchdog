# 重庆交通大学网络看门狗

重庆交通大学校园网（`cqjtu-wlan` / 有线以太网）自动重连看门狗，覆盖 **Windows、Linux、Android、iOS** 四个平台。当网络掉线时，按真实门户状态执行“按需注销 → 动态 AC 登录（带运营商后缀）→ 验证百度真实可达”，并在断线和恢复时提醒用户。

> 发布版本不包含任何人的账号密码。首次使用请在设置中填写自己的账号（教工号或学号）、密码（初始密码为身份证后6位），并从下拉框选择运营商（电信 / 移动 / 联通 / 校园网）；运营商后缀由程序自动补全。AC 参数全自动处理，无需用户设置。

## v2.5 更新

- **Android 后台保活修复与冻结检测**：部分厂商系统（实测 OPPO / ColorOS 的 `OplusHansManager`）会在息屏约 45 秒后冻结前台服务并强制释放 WakeLock，即使已开启电池优化白名单也会停止每 5 秒检测。v2.5 在状态页新增“后台运行”状态：检测到息屏后调度被系统延迟时如实显示“曾受限”与延迟秒数，并提供“后台设置”按钮引导进入应用详情 → 耗电管理，开启“允许完全后台行为”和“允许自启动”。已在 OPPO PGJM10 / ColorOS 14 上实测：息屏 75 秒以上仍持续轮询，息屏状态断线后可自动完成注销、登录并恢复在线。
- **断线日志统一为默认始终记录**：Windows / Linux / Android / iOS 均不再需要勾选开关，默认始终记录运营商主动断线（仅看门狗运行期间、物理链路仍正常且此前在线时的 `在线 → 离线` 转换；手动停止、注销或断开 Wi-Fi/网线不记录）。Windows 将断线日志改为与“使用帮助”同级的“断线日志”表格标签页，直接以表格展示时间与详情；Android 同样为独立表格标签页，Linux 用 `logs --disconnect`，iOS 在设置页点“查看断线日志”。
- **Windows 去掉多余的“网络模式”选项**：程序自动识别当前连接的是有线还是无线并按其重连，不再让用户手动选择自动/仅限有线/仅限无线；保留动态 AC 候选、绕过代理、按需注销和四种运营商下拉框。
- 各端版本统一升级为 **v2.5**（Android `versionName 2.5 / versionCode 7`；iOS `2.5 / build 7`）。

## 各平台产物

| 平台 | 形态 | 说明 |
| --- | --- | --- |
| Windows（正式版） | `重庆交通大学网络看门狗-Windows版.exe` | 单文件 EXE，右下角托盘图标 + 浏览器风格设置面板；双击桌面图标/EXE 会打开主窗口，重复双击会激活已有主窗口；开机自启动仅驻留托盘。断线/恢复弹窗通知；主窗口只保留账号、密码、运营商下拉框，以及“账号设置 / 断线日志 / 使用帮助”三个标签页（日志直接以表格展示，默认始终记录）；右键可切换运营商、设置开机启动、立即重连、项目地址（GitHub）、退出；退出时连同主窗口一起退出。自动识别当前有线/无线网络，无需手动选择网络模式。所有运行数据保存在 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\`，不写 EXE 同级目录 |
| Windows（测试版） | `重庆交通大学网络看门狗-手动点击测试版.exe` | 仅用于测试的手动点击兜底版：用真实 Edge 模拟打开登录页、选运营商、填账号密码、点击登录；支持自动识别当前网络与动态 AC 候选；双击同样打开主窗口；配置/日志/Edge 配置目录同样保存在 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\`；不面向普通用户发布 |
| Linux | `linux_app/`（发布包 `重庆交通大学网络看门狗-Linux版.tar.gz`） | 无图形界面但状态可见：`status`、`watch` 实时面板、`setup`（账号、密码、运营商、网络模式与 SSID；断线日志默认始终记录）、`install` 注册 systemd 用户服务、`logs -f`、`logs --disconnect` 查看运营商主动断线日志、`about` 查看项目地址、桌面环境可选 `notify-send` 弹窗 |
| Android | `android_app/`（`重庆交通大学网络看门狗-Android版.apk`） | 前台服务持续检测，状态栏常驻图标与文字（重要性校验，设为“不重要”会如实显示未开启），断线/恢复弹出通知；后台持有 WakeLock/Wi-Fi Lock 与网络回调；状态页提供“后台运行”状态与“后台设置”按钮，检测到息屏后被系统冻结会如实提示并引导 ColorOS 等系统开启“允许完全后台行为 / 允许自启动”；WebView 四标签页（状态 / 账号设置 / 断线日志 / 使用帮助），断线日志为默认始终记录的表格，帮助页提供项目地址；`versionName 2.5` / `versionCode 7` |
| iOS | `ios_app/`（`重庆交通大学网络看门狗-iOS版-源码.zip`） | 完整 SwiftUI Xcode 工程源码（版本 2.5 / build 7，需在 Mac 上用 Xcode 签名编译；Windows 无法生成 IPA）；断线日志默认始终记录，设置页可点“查看断线日志”，帮助页提供项目地址链接 |

## 核心原理（踩过的坑与本次修复）

1. **只认真实可达**：`https://www.baidu.com` 真正可达才算成功；门户返回 `result=1` 不代表真正联网。
2. **不强制连接 Wi-Fi**：
   - Windows 通过 IP Helper 枚举物理网卡（`if_type=6` 有线 / `if_type=71` 无线），过滤 Loopback、APIPA `169.254.*`、Clash/TUN `198.18.0.0/15` 及 VMware/VPN 等虚拟网卡。
   - 网络模式：Windows 正式版与测试版固定自动识别当前网络（有线优先，不提供手动模式选项）；Linux 版仍支持 `auto`（默认，有线优先）、`wired`（仅限有线）、`wifi`（仅限无线，可自定义 SSID，默认 `cqjtu-wlan`）。
   - 检测到有效有线 IP 或 `172.19.7.17` 已可通过有线访问时，直接跳过 `netsh wlan connect`。
   - 调用 `netsh wlan connect` 前先解析 `netsh wlan show interfaces`（兼容中英文系统）；若 `Software Off` / `Hardware Off` 或 `软件/硬件 关闭`，直接跳过并记录明确日志，避免反复 `0x80342002` 与阻塞等待。
3. **不硬编码无线 AC 参数**：
   - 移除登录接口中无条件写死的 `wlan_ac_ip=172.30.20.254`、`wlan_ac_name=Ruijie_Ac_e7b008`。
   - 所有对 `172.19.7.17` 和外网探针（如 `http://connect.rom.miui.com/generate_204`）的请求都绕过系统代理（Python 使用 `ProxyHandler({})`，iOS 使用空 `connectionProxyDictionary`）。
   - 掉线时先禁止跟随重定向探测门户跳转，从 `Location` 或响应正文中动态提取 `wlanacip` / `wlanacname` / `wlanuserip`。
   - AC 候选顺序：**动态提取 → 空值 `("", "")`（适配有线直连）→ 仅确认无线接入时才用历史 Wi-Fi AC 兜底**；不提供用户手动设置 AC 参数。
4. **按需注销，避免无效 `Radius注销失败`**：
   - 先请求 `http://172.19.7.17/drcom/chkstatus` 获取真实在线状态、IP、账号、已用流量和在线时长。
   - 仅在门户显示在线但外网不通（假死会话）或登录返回会话冲突时，才先执行 `eportal/portal/logout`，否则直接登录。
5. **真实接口与运营商后缀**：
   - 注销：`http://172.19.7.17:801/eportal/portal/logout`
   - 登录：`http://172.19.7.17:801/eportal/portal/login`，账号格式 `,0,账号+运营商后缀`
   - 电信 `@telecom`、移动 `@cmcc`、联通 `@unicom`、教师/校园网无后缀
6. **MAC 使用占位符 `000000000000`** 即可，不需要注入或改写 MAC。
7. **Clash TUN 取 IP 问题**：只取真实物理网卡 IPv4，排除 `198.18.0.0/15`、APIPA 等虚拟地址，避免“非本机终端”。

## 目录结构

```text
watchdog_script/   Windows 正式版（Python + pystray + Edge app 设置面板）
watchdog_v3/       Windows 手动点击测试版（仅测试）
linux_app/         Linux 版（单文件 Python + systemd 用户服务）
android_app/       Android 版（纯 SDK 工具链构建，无需 Gradle）
ios_app/           iOS SwiftUI Xcode 工程源码
tests/             离线单元测试（Windows 网络/门户/登录策略）
```

## 测试与构建

- 离线单测：`python tests/test_network_upgrade.py`（覆盖网卡过滤与模式优先级、中英文 WLAN 开关解析、radio off 跳过 netsh、AC 候选顺序、动态提取、`ProxyHandler({})`、假死才注销、冲突重试等）；`python tests/test_launch_behavior.py`（启动面板与托盘行为）；`python tests/test_release_v25.py`（v2.5 数据目录、断线日志默认记录与判定、Windows 去掉网络模式、Android 后台冻结检测/后台设置/版本号、项目地址与各端提示文案）
- Windows：`python watchdog_script/build_script_exe.py`、`python watchdog_v3/build_exe.py`（PyInstaller，单文件 + 托盘图标）
- Android：`python android_app/tools/build_android.py`（需要 JDK 17 + Android SDK platform 34 + build-tools 34.0.0；签名密钥与密码在本地 `android_app/keystore/`，已被 `.gitignore` 排除；构建时自动运行 `PortalUrlsSelfTest`）
- Linux：直接使用 `linux_app/cqjtu-net-watchdog.py`，或解压发布包后在目标机执行 `setup` / `install`
- iOS：在 Mac 上用 Xcode 打开 `ios_app/CQJTUWatchdog.xcodeproj`，配置自己的开发者 Team 后安装（详见 `ios_app/README.md`；Windows 环境无法编译验证）

## 安全约定

- 源码、构建产物、README 与 git 历史中都不包含用户账号密码。
- 本地运行时配置文件 `campus_settings.json`、日志、浏览器 profile 目录、安卓签名 keystore 均被 `.gitignore` 排除。
- 密码保存在本机：Windows 为 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\campus_settings.json`（账号、密码、运营商、SSID 等；网络模式固定自动，断线日志始终开启；Edge 配置与日志也在同目录，均不写在 EXE 旁边）；Android 为应用私有 `SharedPreferences`（断线日志恒开，位于应用私有 `files/disconnect_events.log`）；Linux 为 `~/.config/cqjtu-net-watchdog/settings.json`（权限 600，断线日志恒开，位于 `~/.local/state/cqjtu-net-watchdog/disconnects.log`）；iOS 密码为系统钥匙串，其余设置在 UserDefaults，断线日志恒开，位于应用 Documents 目录。
- 断线日志内容仅包含本地时间与“运营商主动断开连接”说明，不包含账号、密码等凭据。
- Windows 自 v2.4 起首次运行会自动迁移旧版 EXE 同级目录中的 `campus_settings.json`，并清理旧版生成的 `script_watchdog.log`、`watchdog.log`、`script_recovery.gate`、`edge_ui_profile/`、`edge_profile_v2/`、`browser_evidence/`。