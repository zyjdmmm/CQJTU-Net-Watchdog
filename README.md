# 重庆交通大学网络看门狗

重庆交通大学校园网（`cqjtu-wlan` / 有线以太网）自动重连看门狗，覆盖 **Windows、Linux、Android、iOS** 四个平台。当网络掉线时，按真实门户状态执行“按需注销 → 动态 AC 登录（带运营商后缀）→ 验证百度真实可达”，并在断线和恢复时提醒用户。

> 发布版本不包含任何人的账号密码。首次使用请在设置中填写自己的账号（教工号或学号）、密码（初始密码为身份证后6位），并从下拉框选择运营商（电信 / 移动 / 联通 / 校园网）；运营商后缀由程序自动补全。AC 参数全自动处理，无需用户设置。

## v2.4 新增

- **运营商主动断线日志**：Windows / Linux / Android / iOS 均可选择是否记录“记录运营商断线日志”。仅在**看门狗运行期间、网络物理链路仍正常、此前在线**的 `在线 → 离线` 转换时记录，并附检测时间；用户手动停止、手动注销、打开门户手动兜底、关闭 Wi-Fi 或拔掉网线均不记录。各端均提供查看日志入口（Windows 设置面板按钮 / 托盘菜单、Linux `logs --disconnect`、Android 设置页按钮、iOS 设置页按钮）。
- **Windows 运行数据不再写到 EXE 同级目录**：账号设置、日志、gate、Edge 设置面板配置与浏览器测试配置统一保存到 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\`（例如 `C:\Users\<用户名>\AppData\Local\CQJTU-Net-Watchdog\`）。把 EXE 放在桌面也不会产生任何配置文件或浏览器目录。首次运行 v2.4 时会把旧版同级目录的 `campus_settings.json` 自动迁移过去，并清理旧版生成的配置文件/日志/Edge 配置目录。Linux 版原本就使用 XDG 目录（`~/.config`、`~/.local/state`），无需迁移。
- **项目地址入口**：Windows 帮助页与托盘菜单、Linux `about` 命令与 `status`、Android 帮助页、iOS 帮助页均提供项目主页 `https://github.com/zyjdmmm/CQJTU-Net-Watchdog`。
- **账号/密码提示**：各平台统一为“教工号或学号”与“初始密码为身份证后6位”。
- 各端版本统一升级为 **v2.4**（Android `versionName 2.4 / versionCode 6`；iOS `2.4 / build 6`）。

## 各平台产物

| 平台 | 形态 | 说明 |
| --- | --- | --- |
| Windows（正式版） | `重庆交通大学网络看门狗-Windows版.exe` | 单文件 EXE，右下角托盘图标 + 浏览器风格设置面板；双击桌面图标/EXE 会打开主窗口，重复双击会激活已有主窗口；开机自启动仅驻留托盘。断线/恢复弹窗通知；主窗口只保留账号、密码、运营商下拉框、网络模式下拉框、运营商断线日志勾选/查看按钮；右键可切换运营商、网络模式（自动/仅限有线/仅限无线）、开机启动、记录运营商断线日志、立即重连、项目地址（GitHub）、退出；退出时连同主窗口一起退出。所有运行数据保存在 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\`，不写 EXE 同级目录 |
| Windows（测试版） | `重庆交通大学网络看门狗-手动点击测试版.exe` | 仅用于测试的手动点击兜底版：用真实 Edge 模拟打开登录页、选运营商、填账号密码、点击登录；同样支持网络模式与动态 AC 候选；双击同样打开主窗口；配置/日志/Edge 配置目录同样保存在 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\`；不面向普通用户发布 |
| Linux | `linux_app/`（发布包 `重庆交通大学网络看门狗-Linux版.tar.gz`） | 无图形界面但状态可见：`status`、`watch` 实时面板、`setup`（可设置是否记录运营商断线日志）、`install` 注册 systemd 用户服务、`logs -f`、`logs --disconnect` 查看运营商主动断线日志、`about` 查看项目地址、桌面环境可选 `notify-send` 弹窗 |
| Android | `android_app/`（`重庆交通大学网络看门狗-Android版.apk`） | 前台服务持续检测，状态栏常驻图标与文字（重要性校验，设为“不重要”会如实显示未开启），断线/恢复弹出通知；后台持有 WakeLock/Wi-Fi Lock 与网络回调，电池优化设为“不限制”后后台断连可立即响应；WebView 设置页只保留账号、密码、运营商下拉框与运营商断线日志开关/查看按钮，帮助页提供项目地址；`versionName 2.4` / `versionCode 6` |
| iOS | `ios_app/`（`重庆交通大学网络看门狗-iOS版-源码.zip`） | 完整 SwiftUI Xcode 工程源码（版本 2.4，需在 Mac 上用 Xcode 签名编译；Windows 无法生成 IPA）；设置页含运营商断线日志开关/查看与项目地址链接 |

## 核心原理（踩过的坑与本次修复）

1. **只认真实可达**：`https://www.baidu.com` 真正可达才算成功；门户返回 `result=1` 不代表真正联网。
2. **不强制连接 Wi-Fi**：
   - Windows 通过 IP Helper 枚举物理网卡（`if_type=6` 有线 / `if_type=71` 无线），过滤 Loopback、APIPA `169.254.*`、Clash/TUN `198.18.0.0/15` 及 VMware/VPN 等虚拟网卡。
   - 网络模式：`auto`（默认，有线优先）、`wired`（仅限有线）、`wifi`（仅限无线，可自定义 SSID，默认 `cqjtu-wlan`）。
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

- 离线单测：`python tests/test_network_upgrade.py`（覆盖网卡过滤与模式优先级、中英文 WLAN 开关解析、radio off 跳过 netsh、AC 候选顺序、动态提取、`ProxyHandler({})`、假死才注销、冲突重试等）；`python tests/test_launch_behavior.py`（启动面板与托盘行为）；`python tests/test_release_v24.py`（v2.4 数据目录、断线日志开关与判定、项目地址与各端提示文案）
- Windows：`python watchdog_script/build_script_exe.py`、`python watchdog_v3/build_exe.py`（PyInstaller，单文件 + 托盘图标）
- Android：`python android_app/tools/build_android.py`（需要 JDK 17 + Android SDK platform 34 + build-tools 34.0.0；签名密钥与密码在本地 `android_app/keystore/`，已被 `.gitignore` 排除；构建时自动运行 `PortalUrlsSelfTest`）
- Linux：直接使用 `linux_app/cqjtu-net-watchdog.py`，或解压发布包后在目标机执行 `setup` / `install`
- iOS：在 Mac 上用 Xcode 打开 `ios_app/CQJTUWatchdog.xcodeproj`，配置自己的开发者 Team 后安装（详见 `ios_app/README.md`；Windows 环境无法编译验证）

## 安全约定

- 源码、构建产物、README 与 git 历史中都不包含用户账号密码。
- 本地运行时配置文件 `campus_settings.json`、日志、浏览器 profile 目录、安卓签名 keystore 均被 `.gitignore` 排除。
- 密码保存在本机：Windows 为 `%LOCALAPPDATA%\CQJTU-Net-Watchdog\campus_settings.json`（账号、密码、运营商、网络模式、SSID、断线日志开关；Edge 配置与日志也在同目录，均不写在 EXE 旁边）；Android 为应用私有 `SharedPreferences`（断线日志在应用私有 `files/disconnect_events.log`）；Linux 为 `~/.config/cqjtu-net-watchdog/settings.json`（权限 600，断线日志在 `~/.local/state/cqjtu-net-watchdog/disconnects.log`）；iOS 密码为系统钥匙串，其余设置在 UserDefaults，断线日志在应用 Documents 目录。
- 断线日志内容仅包含本地时间与“运营商主动断开连接”说明，不包含账号、密码等凭据。
- Windows 首次运行 v2.4 时自动迁移旧版 EXE 同级目录中的 `campus_settings.json`，并清理旧版生成的 `script_watchdog.log`、`watchdog.log`、`script_recovery.gate`、`edge_ui_profile/`、`edge_profile_v2/`、`browser_evidence/`。