# 重庆交通大学网络看门狗 · macOS 版

菜单栏常驻应用。持续检查网络，运营商主动断开后按动态 AC 策略自动重连；关闭主窗口后仍在菜单栏运行。

## 构建

需要 macOS 13+ 和 Xcode Command Line Tools：

```bash
chmod +x macos_app/build_macos.sh
bash macos_app/build_macos.sh
```

产物：`macos_app/dist/CQJTU-Net-Watchdog-v2.10-macOS.zip`（包含通用二进制，支持 Apple Silicon 与 Intel）。

## 功能

- 账号（教工号或学号）、密码（初始密码为身份证后 6 位）、运营商下拉选择（电信/移动/联通/校园网）
- 密码保存到本机钥匙串；配置位于 `~/Library/Application Support/CQJTU-Net-Watchdog/`
- 自动识别当前物理网卡（优先有线，过滤 TUN/Clash 虚拟网卡）
- 断线时先查 `chkstatus`，仅在假死会话或登录冲突时注销；动态 AC → 空 AC → 仅无线时历史 AC
- 在线检测优先使用 `generate_204` 轻量探针，单次失败间隔 0.6 秒重试，连续两次被门户拦截才判定离线；只有 204 探针因非门户原因失败时才用百度 HTTPS 兜底，登录验证也以 204 为准
- 所有门户与外网探针绕过系统代理
- 菜单栏图标显示状态；断线、重连弹通知；支持菜单栏勾选开机启动
- 默认记录运营商主动断线日志：`~/Library/Application Support/CQJTU-Net-Watchdog/disconnect_events.log`

## 说明

- 本应用为 ad-hoc 签名，首次打开如被 Gatekeeper 拦截，请右键选择「打开」。
- 开机启动依赖「登录项」，建议先将 `.app` 拖入「应用程序」文件夹后再勾选。
- 构建脚本可由仓库根目录的 GitHub Actions 工作流在 macOS runner 上自动完成编译与单元测试。