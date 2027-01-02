# 重庆交通大学网络看门狗 · Linux 版

无图形界面，但状态一眼可见：命令行状态面板、实时 `watch`、systemd 用户服务、状态文件、日志，以及桌面环境下的断线/恢复弹窗。纯 Python 3 标准库，无第三方依赖。

版本 `2.10`。账号提示为“教工号或学号”，密码提示为“初始密码为身份证后6位”。

## 文件

- `cqjtu-net-watchdog.py`：单文件程序（复制为 `cqjtu-net-watchdog` 即可直接运行）。

## 三步开始

```bash
chmod +x cqjtu-net-watchdog.py
./cqjtu-net-watchdog.py setup      # 填写账号（教工号或学号）、密码（初始密码为身份证后6位）、运营商、网络模式与 SSID（断线日志默认始终记录）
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
| `cqjtu-net-watchdog` / `status` | 查看服务是否正在运行、在线/恢复中/已断开、本机 IP、网络模式/当前链路、运营商、最近检测与恢复次数 |
| `cqjtu-net-watchdog watch` | 终端实时面板，每秒刷新，Ctrl+C 退出 |
| `cqjtu-net-watchdog setup` | 修改账号（教工号或学号）、密码（初始密码为身份证后6位）、运营商、网络模式与 SSID 并保存到 `~/.config/cqjtu-net-watchdog/settings.json`（权限 600）；断线日志默认始终记录，无需开启 |
| `cqjtu-net-watchdog logs -f` | 查看并跟踪运行日志 `~/.local/state/cqjtu-net-watchdog/watchdog.log` |
| `cqjtu-net-watchdog logs --disconnect` | 查看运营商主动断线日志 `~/.local/state/cqjtu-net-watchdog/disconnects.log`（仅记录看门狗运行期间、链路正常时被运营商断开的时刻；手动 `logout`、`stop` 或断网不记录） |
| `cqjtu-net-watchdog about` | 显示项目地址 `https://github.com/zyjdmmm/CQJTU-Net-Watchdog` 与配置/日志/状态目录 |
| `cqjtu-net-watchdog logout` | 手动注销；会标记为用户主动操作，不会被记入运营商断线日志 |
| `cqjtu-net-watchdog restart` | 重启 systemd 用户服务 |
| `cqjtu-net-watchdog reconnect` | 立即手动执行一次：chkstatus → 条件注销 → 动态 AC 候选登录 → 验证网络 |
| `cqjtu-net-watchdog once` | 检测一次；离线则执行恢复 |
| `cqjtu-net-watchdog uninstall` | 卸载服务和命令（加 `--purge` 同时删除账号配置） |

## 状态含义

- 在线：轻量请求 `http://connect.rom.miui.com/generate_204` 返回 204（零字节响应）；单次失败会间隔 0.6 秒重试，连续两次被门户拦截才判定离线；只有 204 探针因超时/5xx 等非门户原因失败时才用百度 HTTPS 兜底。
- 正在恢复 / 已断开：网络不可达；程序按网络模式检查物理链路。`auto` 优先有线、`wired` 永不调用 Wi-Fi、`wifi` 仅限无线；检测到有线 IP 或门户可达时跳过 `nmcli`；需要连 Wi-Fi 且无线射频被禁用时直接跳过并记录日志。随后请求 `/drcom/chkstatus`：只有门户显示在线但当前网络不可达（假死会话）或登录冲突时才先注销，否则直接登录；AC 全自动按“动态提取 → 空值直连 → 仅无线时旧 AC 兜底”的顺序尝试，无需用户设置，登录后每 0.55 秒轮询 `generate_204` 验证（非门户原因失败才在末尾用百度兜底）。
- 未配置账号：还没有填写账号密码，运行 `setup` 即可。
- 桌面环境下若安装了 `notify-send`（多数桌面发行版自带），断线和恢复时会弹出桌面通知；无桌面环境时自动跳过，不影响运行。

## 说明

- 项目地址：`https://github.com/zyjdmmm/CQJTU-Net-Watchdog`（`about` 或 `status` 可查看）。
- 配置、日志与状态均位于用户目录（`~/.config/cqjtu-net-watchdog/` 与 `~/.local/state/cqjtu-net-watchdog/`），不会写入程序所在目录。
- 发布包不包含任何账号密码，首次使用必须自己运行 `setup`。
- 支持 NetworkManager 的发行版（Ubuntu / Debian / Fedora 等桌面版）可自动拉起配置的 SSID（默认 `cqjtu-wlan`，可在 `setup` 中修改）；其他网络管理方式只做门户重连并记录日志。
- 所有门户和外网探针请求始终使用 `ProxyHandler({})` 绕过系统代理；`chkstatus` 探测不跟随重定向。
- 若希望退出登录后仍保持看门狗运行，可执行：`loginctl enable-linger "$USER"`。
- 查看 systemd 服务状态：`systemctl --user status cqjtu-net-watchdog`。