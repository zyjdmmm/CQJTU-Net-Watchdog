# 重庆交通大学网络看门狗 · Android 版

版本 `2.4`（versionCode 6），包名 `com.cqjtu.campusnet`，minSdk 26 / targetSdk 34，应用显示名：**重庆交通大学网络看门狗**。

## 功能

- 前台服务每 5 秒通过 Wi-Fi 网卡检测 `https://www.baidu.com` 是否真实可达（不受移动数据影响）。
- 掉线时先用不跟随重定向的请求探测 `generate_204` 与门户根页，动态提取 `wlanacip` / `wlanacname` / `wlanuserip`；再请求 `/drcom/chkstatus`，只有门户显示在线但百度不通（假死会话）或登录提示会话冲突时才先调用 `:801/eportal/portal/logout`，否则直接登录。
- AC 全自动处理，按“动态提取 → 空值直连 → 旧 Wi-Fi AC 兜底”的顺序尝试，不提供用户手动设置入口；每个候选都用所选运营商（电信/移动/联通/校园网）请求 `:801/eportal/portal/login`，并以百度真实可达为准。
- 状态栏常驻前台通知，4 种状态图标与文字；断线和恢复时通过高优先级通知渠道弹出通知。
- 通知权限状态会同时检查系统通知总开关、状态栏通知渠道和断线通知渠道的重要性；把通知右滑设为“不重要”或关闭渠道后，应用内会如实显示“未开启”，点击按钮可直接进入对应渠道设置恢复。
- 后台运行时持有 Partial WakeLock 与 Wi-Fi Lock，并注册 Wi-Fi 网络回调；设为“不限制”电池优化后，息屏/切到后台也会持续每 5 秒检测，Wi-Fi 断连或门户掉线会立即更新通知并触发恢复，不再依赖界面在前台。
- WebView 现代风格三页：状态 / 账号设置 / 简版帮助。设置页只保留账号（提示“教工号或学号”）、密码（提示“初始密码为身份证后6位”）、运营商下拉框（电信 / 移动 / 联通 / 校园网）、运营商断线日志开关与“查看断线日志”按钮；帮助页提供项目地址 `https://github.com/zyjdmmm/CQJTU-Net-Watchdog`。
- 运营商主动断线日志：仅在看门狗运行期间、Wi-Fi 仍连接且此前在线时，检测到运营商侧断开才记录（app 私有 `files/disconnect_events.log`）；用户手动停止、打开门户手动注销或断开 Wi-Fi 均不记录。日志可在设置页直接弹窗查看。
- 开机自启（上次保持运行状态时）；账号、密码、运营商只保存在应用私有 `SharedPreferences`，发布 APK 不含任何默认账号密码。
- 支持“打开门户网页”手动兜底。

## 构建

```bash
python tools/build_android.py
```

需要环境变量或默认路径 `D:\AndroidToolchain` 下的 JDK 17、Android SDK platform 34、build-tools 34.0.0。签名密钥 `keystore/campusnet.keystore` 和 `keystore/keystore.properties`（`store_password=...`）只保存在本地，已被 `.gitignore` 排除；新增/重新构建时也可用环境变量 `CAMPUS_ANDROID_KS_PASS` 提供签名密码。构建脚本会自动运行 `tools/PortalUrlsSelfTest.java` 并执行 `apksigner verify`。

产物：`dist/重庆交通大学网络看门狗-Android版.apk`，并复制到项目根目录同名文件。

## 使用要点

1. 安装后打开 App，填写自己的校园网账号、密码，选择运营商，点击“保存并启动看门狗”。
2. 允许通知（不要把通知设为“不重要”或关闭），按提示把电池优化设为“不限制”，并在系统设置中允许自启动/后台运行。
3. 手机必须连接 `cqjtu-wlan`；若系统提示“此 Wi-Fi 无法访问互联网”，选择保持连接、不切换移动数据。
4. 若一直恢复失败，可点首页“打开门户网页”手动兜底，或核对账号、密码、运营商；AC 参数由程序自动处理，无需设置。