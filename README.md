# 重庆交通大学网络看门狗

重庆交通大学校园网（`cqjtu-wlan`）自动重连看门狗，覆盖 **Windows、Linux、Android、iOS** 四个平台。当学校网络掉线时，自动完成“真实注销 → 真实登录（带 AC 参数与所选运营商）→ 验证百度真实可达”，并在断线和恢复时提醒用户。

> 发布版本不包含任何人的账号密码。首次使用请在设置中填写自己的校园网账号、密码，并选择运营商（电信 / 移动 / 联通 / 校园网无后缀）。

## 各平台产物

| 平台 | 形态 | 说明 |
| --- | --- | --- |
| Windows（正式版） | `重庆交通大学网络看门狗-Windows版.exe` | 单文件 EXE，右下角托盘图标 + 浏览器风格设置面板；断线/恢复弹窗通知；右键可设置账号密码、运营商、开机启动、立即重连、退出；退出时连同主窗口一起退出 |
| Windows（测试版） | `重庆交通大学网络看门狗-手动点击测试版.exe` | 仅用于测试的手动点击兜底版：用真实 Edge 模拟打开登录页、选运营商、填账号密码、点击登录；不面向普通用户发布 |
| Linux | `linux_app/`（发布包 `重庆交通大学网络看门狗-Linux版.tar.gz`） | 无图形界面但状态可见：`status`、`watch` 实时面板、`setup`、`install` 注册 systemd 用户服务、`logs -f`、桌面环境可选 `notify-send` 弹窗 |
| Android | `android_app/`（`重庆交通大学网络看门狗-Android版.apk`） | 前台服务持续检测，状态栏常驻图标与文字，断线/恢复弹出通知；WebView 设置页提供运营商下拉选择；`versionName 2.0` |
| iOS | `ios_app/`（`重庆交通大学网络看门狗-iOS版-源码.zip`） | 完整 SwiftUI Xcode 工程源码（需在 Mac 上用 Xcode 签名编译；Windows 无法生成 IPA） |

## 核心原理（踩过的坑）

1. **只认真实可达**：`https://www.baidu.com` 真正可达才算成功；门户返回 `result=1` 不等于成功。
2. **登录必须带 AC 参数**，否则会出现“假成功”：
   - `wlan_ac_ip = 172.30.20.254`
   - `wlan_ac_name = Ruijie_Ac_e7b008`
3. **真实注销接口**：`http://172.19.7.17:801/eportal/portal/logout`（旧的 `/drcom/logout` 无效）。
4. **真实登录接口**：`http://172.19.7.17:801/eportal/portal/login`，账号格式为 `,0,账号+运营商后缀`：
   - 电信 `@telecom`
   - 移动 `@cmcc`
   - 联通 `@unicom`
   - 校园网（无后缀）
5. **MAC 使用占位符 `000000000000`** 即可，不需要注入或改写 MAC。
6. **Clash TUN 取 IP 问题**：必须取真实 WLAN 网卡的 IPv4（排除 `198.18.0.0/15` 等虚拟网卡地址），否则注销/登录会报“非本机终端”。

## 目录结构

```text
watchdog_script/   Windows 正式版（Python + pystray + Edge app 设置面板）
watchdog_v3/       Windows 手动点击测试版（仅测试）
linux_app/         Linux 版（单文件 Python + systemd 用户服务）
android_app/       Android 版（纯 SDK 工具链构建，无需 Gradle）
ios_app/           iOS SwiftUI Xcode 工程源码
```

## 构建

- Windows：`python watchdog_script/build_script_exe.py`、`python watchdog_v3/build_exe.py`（PyInstaller）
- Android：`python android_app/tools/build_android.py`（需要 JDK 17 + Android SDK platform 34 + build-tools 34.0.0；签名密钥与密码在本地 `android_app/keystore/`，已被 `.gitignore` 排除）
- Linux：直接使用 `linux_app/cqjtu-net-watchdog.py`，或解压发布包后在目标机执行 `setup` / `install`
- iOS：在 Mac 上用 Xcode 打开 `ios_app/CQJTUWatchdog.xcodeproj`，配置自己的开发者 Team 后安装（详见 `ios_app/README.md`）

## 安全约定

- 源码、构建产物、README 与 git 历史中都不包含用户账号密码。
- 本地运行时配置文件 `campus_settings.json`、日志、浏览器 profile 目录、安卓签名 keystore 均被 `.gitignore` 排除。
- 密码保存在本机：Windows 为本机同目录 `campus_settings.json`；Android 为应用私有 `SharedPreferences`；Linux 为 `~/.config/cqjtu-net-watchdog/settings.json`（权限 600）；iOS 为系统钥匙串。