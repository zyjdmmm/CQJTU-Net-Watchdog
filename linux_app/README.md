# 重庆交通大学网络看门狗 · Linux 版

无图形界面，但状态一眼可见：命令行状态面板、实时 `watch`、systemd 用户服务、状态文件、日志，以及桌面环境下的断线/恢复弹窗。纯 Python 3 标准库，无第三方依赖。

## 文件

- `cqjtu-net-watchdog.py`：单文件程序（复制为 `cqjtu-net-watchdog` 即可直接运行）。

## 三步开始

```bash
chmod +x cqjtu-net-watchdog.py
./cqjtu-net-watchdog.py setup      # 填写自己的账号、密码，选择运营商（电信/移动/联通/校园网）
./cqjtu-net-watchdog.py install    # 安装到 ~/.local/bin 并注册为 systemd 用户服务，立即启动
cqjtu-net-watchdog status          # 查看状态（或直接输入 cqjtu-net-watchdog）
```

如果 `~/.local/bin` 不在 PATH 中：

```bash
export PATH="$HOME/.local/bin:$PATH"   # 建议写进 ~/.bashrc
```

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `cqjtu-net-watchdog` / `status` | 查看服务是否正在运行、在线/恢复中/已断开、本机 Wi-Fi IP、运营商、最近检测与恢复次数 |
| `cqjtu-net-watchdog watch` | 终端实时面板，每秒刷新，Ctrl+C 退出 |
| `cqjtu-net-watchdog setup` | 修改账号、密码、运营商并保存到 `~/.config/cqjtu-net-watchdog/settings.json`（权限 600） |
| `cqjtu-net-watchdog logs -f` | 查看并跟踪日志 `~/.local/state/cqjtu-net-watchdog/watchdog.log` |
| `cqjtu-net-watchdog restart` | 重启 systemd 用户服务 |
| `cqjtu-net-watchdog reconnect` | 立即手动执行一次 注销 → 登录 → 验证百度 |
| `cqjtu-net-watchdog once` | 检测一次；离线则执行恢复 |
| `cqjtu-net-watchdog uninstall` | 卸载服务和命令（加 `--purge` 同时删除账号配置） |

## 状态含义

- 在线：`https://www.baidu.com` 真实可达。
- 正在恢复 / 已断开：百度不可达；程序会先确认 `cqjtu-wlan` 连接，必要时调用 `nmcli` 重新连接已保存的 Wi-Fi，然后执行门户注销 → 门户登录（带 AC 参数与所选运营商）→ 验证百度。
- 未配置账号：还没有填写账号密码，运行 `setup` 即可。
- 桌面环境下若安装了 `notify-send`（多数桌面发行版自带），断线和恢复时会弹出桌面通知；无桌面环境时自动跳过，不影响运行。

## 说明

- 发布包不包含任何账号密码，首次使用必须自己运行 `setup`。
- 支持 NetworkManager 的发行版（Ubuntu / Debian / Fedora 等桌面版）可自动拉起已保存的 `cqjtu-wlan`；其他网络管理方式只做门户重连并记录日志。
- 若希望退出登录后仍保持看门狗运行，可执行：`loginctl enable-linger "$USER"`。
- 查看 systemd 服务状态：`systemctl --user status cqjtu-net-watchdog`。