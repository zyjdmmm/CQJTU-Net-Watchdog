# 重庆交通大学网络看门狗 · 鸿蒙版（HarmonyOS NEXT）

ArkTS Stage 模型应用，支持手机、平板与 2in1 设备。功能与 Windows/Android 版一致：

- 账号（教工号或学号）、密码（初始密码为身份证后 6 位）、运营商选择（电信/移动/联通/校园网）
- 每 5 秒轮询外网：优先请求 `generate_204`（零字节 204），单次失败间隔 0.6 秒重试，连续两次被门户拦截才判定离线；只有 204 探针因非门户原因失败时才用百度 HTTPS 兜底；断线时查询 `chkstatus`，仅假死会话或登录冲突时注销
- AC 候选顺序：动态提取 → 空值（有线直连）→ 仅无线接入时历史 Wi-Fi AC
- 使用 `rcp` 会话显式设置 `autoRedirect: false` 与 `proxy: 'no-proxy'`，不跟随门户跳转、不经过系统代理
- 只把 Wi-Fi / 以太网网卡视为校园网接入；移动数据不触发自动登录
- 后台长时任务（`dataTransfer`）保持轮询；断线、恢复发送本地通知
- 默认记录运营商主动断线日志：应用沙箱 `filesDir/disconnect_events.log`
- 账号密码保存在应用私有首选项 `cqjtu_watchdog` 中

## 目录结构

```
AppScope/                         应用级配置与图标
entry/
  build-profile.json5             入口模块构建配置
  src/main/module.json5           权限、后台模式 dataTransfer、入口 Ability
  src/main/ets/entryability/      EntryAbility
  src/main/ets/service/           PortalClient.ets / WatchdogEngine.ets
  src/main/ets/pages/Index.ets    状态 / 账号设置 / 断线日志 / 使用帮助
build-profile.json5               兼容 SDK 5.0.0(12)
hvigor/hvigor-config.json5
```

## 在 DevEco Studio 中构建

当前仓库在 Windows 环境生成，未在本地安装 HarmonyOS SDK，因此没有预编译 HAP。

1. 安装 DevEco Studio 5.0 或更高版本（HarmonyOS NEXT，API 12+）。
2. 用 DevEco Studio 打开 `harmony_app` 目录，等待 Hvigor Sync 完成（若 IDE 提示缺少 Hvigor wrapper，请让 IDE 自动修复/重新 Sync）。
3. 打开 `File > Project Structure > Signing Configs`，勾选 `Automatically generate signature` 完成自动签名。
4. 连接 HarmonyOS 真机并允许 USB 调试，点击 Run；或执行 `Build > Build Hap(s)/APP(s) > Build Hap(s)` 生成 entry 的 HAP。
5. 首次启动允许通知权限；在系统电池管理里将该应用设为「不允许电池优化/允许后台活动」，并保留常驻长时任务通知。

## 后台运行说明

- `module.json5` 声明 `ohos.permission.KEEP_BACKGROUND_RUNNING` 与 `backgroundModes: ["dataTransfer"]`。
- 启动看门狗时调用 `backgroundTaskManager.startBackgroundRunning` 申请长时任务；停止或退出时释放。
- 鸿蒙的省电策略仍可能回收后台应用；若被杀掉，重新打开应用后会按上次启动状态自动恢复看门狗。
- `compatibleSdkVersion` 为 `5.0.0(12)`；如果使用更高 API 的 SDK，DevEco 可能提示升级编译版本，按提示调整即可。