# 重庆交通大学网络看门狗 · iOS 版（源码工程）

版本 `2.10`（build 11）。这是完整的 SwiftUI iOS 工程源码，应用显示名为 **重庆交通大学网络看门狗**。

> 重要说明：当前制作环境是 Windows，没有 macOS / Xcode，因此**无法在本机编译、签名并生成可安装的 IPA**。需要在 Mac 上用 Xcode 打开本工程，选择自己的开发者账号签名后安装到 iPhone。所有业务逻辑（真实注销 → 带 AC 参数和所选运营商登录 → 用 `generate_204` 轻量验证并防单次抖动、状态切换、断线/恢复本地通知、账号与运营商保存、钥匙串保存密码）均已写在源码中，但尚未经过 Xcode 实机编译验证。

## 在 Mac 上安装到 iPhone

1. 解压后双击 `CQJTUWatchdog.xcodeproj`（需要 macOS + Xcode 15 或更新版本，iOS 16+）。
2. 在 Xcode 左侧选择工程 `CQJTUWatchdog` → Target `CQJTUWatchdog` → **Signing & Capabilities**：
   - 勾选 **Automatically manage signing**；
   - **Team** 选择你的 Apple ID（个人免费账号也可以，首次需在 Xcode 登录）；
   - 如果提示 Bundle Identifier 被占用，把 `com.cqjtu.watchdog` 改成例如 `com.你的名字.cqjtuwatchdog`。
3. 用数据线连接 iPhone（或同一局域网无线调试），顶部设备选择你的 iPhone，点击 **Run（▶）**。
4. 首次安装后，在 iPhone **设置 → 通用 → VPN 与设备管理** 中信任你的开发者证书；iOS 16+ 还需要在 **设置 → 隐私与安全性 → 开发者模式** 打开开发者模式并重启手机。
5. 打开 App，允许通知；填写自己的校园网账号、密码，选择运营商（电信/移动/联通/校园网），点击“保存并启动看门狗”。

免费 Apple ID 签名的 App 有效期为 7 天，过期后需要重新用 Xcode 安装；付费开发者账号为 1 年。发布版不包含任何账号密码，密码存入系统钥匙串，其他设置存入本机 UserDefaults。

## 功能

- 状态卡片：在线 / 正在恢复 / 已断开 / 未配置账号 / 已停止，显示本机 Wi-Fi IP、最近检测时间、自动恢复次数。
- 检测标准：每 5 秒轻量请求 `http://connect.rom.miui.com/generate_204`（不跟随重定向、绕过代理），返回 204 即在线；单次失败会间隔 0.6 秒重试，连续两次被门户拦截才判定离线；只有 204 探针因超时/5xx 等非门户原因失败时才用百度 HTTPS 兜底。
- 自动恢复：读取 Wi-Fi（en0）IPv4，排除 Clash/TUN 的 198.18/15 假地址 → 不跟随重定向探测门户跳转并动态提取 `wlanacip` / `wlanacname` / `wlanuserip` → 请求 `/drcom/chkstatus`，仅假死在线或登录冲突时才先调用 `:801/eportal/portal/logout` → 按“动态提取 → 空值直连 → 旧 Wi-Fi AC 兜底”的顺序调用 `:801/eportal/portal/login`（带所选运营商后缀）→ 每个候选登录后每 0.55 秒轮询 `generate_204` 验证（正常不再访问百度）。
- 运营商：界面下拉选择电信 / 移动 / 联通 / 校园网，程序自动补全 `@telecom` / `@cmcc` / `@unicom` / 无后缀并持久化。
- 断线和恢复会弹出本地通知；也可在 App 内手动“立即重连”或“打开校园网门户”。
- AC 参数全自动从门户动态提取，不提供用户手动设置入口；所有请求绕过系统代理。
- 账号提示“教工号或学号”，密码提示“初始密码为身份证后6位”。
- 运营商主动断线日志：默认始终记录，无需也不能关闭，设置页可点“查看断线日志”在应用内查看（保存在应用 Documents/disconnect_events.log）。仅在 App 运行期间、Wi-Fi 仍连接且此前在线时记录运营商侧断开；手动停止、打开门户手动注销或断开 Wi-Fi 不记录。
- 帮助区域提供项目地址链接：`https://github.com/zyjdmmm/CQJTU-Net-Watchdog`。

## iOS 后台限制（务必了解）

iOS 不允许普通 App 像 Windows 托盘或 Android 前台服务那样常驻后台持续轮询。本 App 的处理方式：

- App 在前台时：每 5 秒检测一次，断线自动注销→登录→验证 204；
- 切到后台时：向系统申请 `BGAppRefreshTask` 后台刷新（标识 `com.cqjtu.watchdog.refresh`，`UIBackgroundModes=fetch`），实际执行时机由 iOS 决定，可能十几分钟到更久；
- 回到前台时：立即继续检测；如果此时断线会自动恢复；
- 右上角“打开校园网门户”可随时走系统 Safari 手动兜底。

需要最短恢复时间时，请让 App 保持前台，或配合 iOS 快捷指令自动化在连接 `cqjtu-wlan` 时自动打开本 App。

## 文件结构

- `CQJTUWatchdog.xcodeproj`：Xcode 工程
- `CQJTUWatchdog/CQJTUWatchdogApp.swift`：App 入口、后台刷新
- `CQJTUWatchdog/ContentView.swift`：中文界面
- `CQJTUWatchdog/WatchdogModel.swift`：检测/恢复状态机与本地通知
- `CQJTUWatchdog/PortalClient.swift`：门户 URL、Wi-Fi IP、HTTP 请求
- `CQJTUWatchdog/KeychainStore.swift`：钥匙串保存密码
- `CQJTUWatchdog/Info.plist`：中文显示名、ATS 允许 HTTP 门户、本地网络说明、后台刷新标识
- `project.yml`：可选的 XcodeGen 配置（如果工程文件打不开，可用 `xcodegen generate` 重新生成）