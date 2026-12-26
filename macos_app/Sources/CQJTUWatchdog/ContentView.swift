import AppKit
import SwiftUI

private extension Color {
    static let brandBlue = Color(red: 0.13, green: 0.42, blue: 0.92)
    static let brandInk = Color(red: 0.10, green: 0.14, blue: 0.22)
    static let brandMuted = Color(red: 0.39, green: 0.45, blue: 0.56)
    static let pageTop = Color(red: 0.93, green: 0.96, blue: 0.99)
    static let pageBottom = Color(red: 0.92, green: 0.97, blue: 0.98)
    static let cardStroke = Color(red: 0.86, green: 0.90, blue: 0.95)
}

struct ContentView: View {
    @EnvironmentObject private var model: WatchdogModel
    @State private var tab = 0
    @State private var showPassword = false

    var body: some View {
        ZStack {
            LinearGradient(colors: [.pageTop, .pageBottom], startPoint: .topLeading, endPoint: .bottomTrailing)
                .ignoresSafeArea()
            VStack(spacing: 0) {
                header
                tabBar
                    .padding(.horizontal, 26)
                    .padding(.top, 14)
                ScrollView {
                    Group {
                        switch tab {
                        case 0: settingsPane
                        case 1: logsPane
                        default: helpPane
                        }
                    }
                    .padding(.horizontal, 26)
                    .padding(.top, 16)
                    .padding(.bottom, 24)
                }
            }
        }
        .frame(minWidth: 800, minHeight: 620)
        .onAppear { model.reloadLog() }
    }

    private var header: some View {
        HStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .fill(Color.brandBlue)
                Image(systemName: "shield.fill")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundColor(.white)
            }
            .frame(width: 40, height: 40)

            VStack(alignment: .leading, spacing: 2) {
                Text("重庆交通大学网络看门狗")
                    .font(.system(size: 18, weight: .bold))
                    .foregroundColor(.brandInk)
                Text("macOS 版 · 账号设置与自动重连")
                    .font(.system(size: 11))
                    .foregroundColor(.brandMuted)
            }
            Spacer()
            StatusPill(status: model.status)
        }
        .padding(.horizontal, 26)
        .padding(.vertical, 16)
        .background(Color.white.opacity(0.88))
        .overlay(Rectangle().frame(height: 1).foregroundColor(.cardStroke), alignment: .bottom)
    }

    private var tabBar: some View {
        HStack(spacing: 6) {
            tabButton(title: "账号设置", icon: "person.crop.circle", index: 0)
            tabButton(title: "断线日志", icon: "list.bullet.rectangle", index: 1)
            tabButton(title: "使用帮助", icon: "questionmark.circle", index: 2)
        }
        .padding(6)
        .background(Color.white.opacity(0.92))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Color.cardStroke, lineWidth: 1)
        )
    }

    private func tabButton(title: String, icon: String, index: Int) -> some View {
        Button {
            tab = index
            if index == 1 { model.reloadLog() }
        } label: {
            HStack(spacing: 7) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
            .foregroundColor(tab == index ? .white : .brandMuted)
            .background(tab == index ? Color.brandBlue : Color.clear)
            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    private var settingsPane: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 5) {
                Text("账号设置")
                    .font(.system(size: 20, weight: .semibold))
                    .foregroundColor(.brandInk)
                Text("保存后立即生效。程序每 5 秒轮询网络，断开时自动重新登录。")
                    .font(.system(size: 12))
                    .foregroundColor(.brandMuted)
            }

            HStack(spacing: 10) {
                metricCard(title: "当前状态", value: model.status.title)
                metricCard(title: "本机 IP", value: model.localIP.isEmpty ? "—" : model.localIP)
                metricCard(title: "接入方式", value: model.linkLabel)
                metricCard(title: "自动恢复", value: "\(model.recoveries) 次")
            }

            VStack(alignment: .leading, spacing: 14) {
                fieldLabel("校园网账号")
                TextField("教工号或学号", text: $model.account)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 14))

                fieldLabel("密码")
                HStack(spacing: 8) {
                    Group {
                        if showPassword {
                            TextField("初始密码为身份证后6位", text: $model.password)
                        } else {
                            SecureField("初始密码为身份证后6位", text: $model.password)
                        }
                    }
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 14))
                    Button(showPassword ? "隐藏" : "显示") {
                        showPassword.toggle()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundColor(.brandBlue)
                    .frame(width: 38)
                }

                fieldLabel("运营商")
                HStack(spacing: 8) {
                    ForEach(ISP.allCases) { item in
                        Button {
                            model.isp = item
                        } label: {
                            Text(item.title)
                                .font(.system(size: 13, weight: .semibold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 7)
                                .foregroundColor(model.isp == item ? .white : .brandMuted)
                                .background(model.isp == item ? Color.brandBlue : Color.white)
                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .stroke(model.isp == item ? Color.brandBlue : Color.cardStroke, lineWidth: 1)
                                )
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .padding(16)
            .background(Color.white.opacity(0.9))
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Color.cardStroke, lineWidth: 1))

            if !model.formMessage.isEmpty {
                Text(model.formMessage)
                    .font(.system(size: 12))
                    .foregroundColor(.red)
            }

            HStack(spacing: 10) {
                Button("保存并启动看门狗") {
                    _ = model.saveAndStart()
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .tint(.brandBlue)

                Button(model.isRunning ? "停止看门狗" : "已停止") {
                    model.stop()
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .disabled(!model.isRunning)

                Button("立即重连") {
                    model.forceRecover()
                }
                .buttonStyle(.bordered)
                .controlSize(.large)

                Button("打开门户网页") {
                    model.openPortalInBrowser()
                }
                .buttonStyle(.bordered)
                .controlSize(.large)

                Spacer()
            }

            VStack(alignment: .leading, spacing: 8) {
                statusLine
                Text("账号密码仅保存在本机钥匙串，不会上传。关闭窗口后程序仍在菜单栏后台运行。")
                    .font(.system(size: 11))
                    .foregroundColor(.brandMuted)
            }
        }
    }

    private var statusLine: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(model.isRunning ? "看门狗运行中" : "看门狗未运行")
                .font(.system(size: 13, weight: .semibold))
                .foregroundColor(model.isRunning ? .brandBlue : .brandMuted)
            Text(model.detail)
                .font(.system(size: 12))
                .foregroundColor(.brandMuted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 16) {
                Text("上次检测：\(TimeFormat.short(model.lastCheck))")
                Text("上次恢复：\(TimeFormat.short(model.lastRecover))")
            }
            .font(.system(size: 11))
            .foregroundColor(.brandMuted)
        }
    }

    private func metricCard(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 10, weight: .medium))
                .foregroundColor(.brandMuted)
            Text(value)
                .font(.system(size: 13, weight: .semibold))
                .foregroundColor(.brandInk)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(Color.white.opacity(0.9))
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(Color.cardStroke, lineWidth: 1))
    }

    private func fieldLabel(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12, weight: .semibold))
            .foregroundColor(.brandInk)
    }

    private var logsPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("断线日志")
                        .font(.system(size: 20, weight: .semibold))
                        .foregroundColor(.brandInk)
                    Text("仅记录运营商主动断开连接的事件；你自己断网或停止看门狗不会记录。")
                        .font(.system(size: 12))
                        .foregroundColor(.brandMuted)
                }
                Spacer()
                Button("刷新") { model.reloadLog() }
                    .buttonStyle(.bordered)
            }

            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Text("时间").frame(width: 170, alignment: .leading)
                    Text("事件").frame(maxWidth: .infinity, alignment: .leading)
                }
                .font(.system(size: 11, weight: .semibold))
                .foregroundColor(.brandMuted)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(Color(red: 0.96, green: 0.98, blue: 1.0))

                if model.logEntries.isEmpty {
                    VStack(spacing: 8) {
                        Image(systemName: "checkmark.circle")
                            .font(.system(size: 24))
                            .foregroundColor(.brandMuted.opacity(0.6))
                        Text("暂无运营商主动断线记录")
                            .font(.system(size: 13))
                            .foregroundColor(.brandMuted)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 42)
                } else {
                    ForEach(model.logEntries) { entry in
                        HStack(alignment: .top) {
                            Text(entry.time)
                                .font(.system(size: 12, design: .monospaced))
                                .foregroundColor(.brandMuted)
                                .frame(width: 170, alignment: .leading)
                            Text(entry.detail)
                                .font(.system(size: 12))
                                .foregroundColor(.brandInk)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        Divider()
                    }
                }
            }
            .background(Color.white.opacity(0.92))
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Color.cardStroke, lineWidth: 1))

            Text("日志文件：~/Library/Application Support/CQJTU-Net-Watchdog/disconnect_events.log")
                .font(.system(size: 11))
                .foregroundColor(.brandMuted)
        }
    }

    private var helpPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("使用帮助")
                .font(.system(size: 20, weight: .semibold))
                .foregroundColor(.brandInk)

            helpCard(
                icon: "arrow.triangle.2.circlepath",
                title: "自动重连",
                text: "每 5 秒检查一次网络是否畅通。掉线时先查询门户在线状态，仅在假死会话或会话冲突时注销，然后自动尝试动态 AC 候选完成登录。"
            )
            helpCard(
                icon: "menubar.rectangle",
                title: "后台与托盘",
                text: "关闭主窗口不会退出程序，看门狗继续后台运行。点击菜单栏图标可以打开主窗口、立即重连、勾选开机启动或退出。"
            )
            helpCard(
                icon: "doc.text",
                title: "断线日志",
                text: "默认自动记录运营商主动断线事件，保存在用户目录，不会在桌面或程序目录产生配置文件，也不包含账号密码。"
            )
            helpCard(
                icon: "link",
                title: "项目主页",
                text: "github.com/zyjdmmm/CQJTU-Net-Watchdog"
            )
        }
    }

    private func helpCard(icon: String, title: String, text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(Color.brandBlue.opacity(0.10))
                Image(systemName: icon)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundColor(.brandBlue)
            }
            .frame(width: 34, height: 34)
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundColor(.brandInk)
                Text(text)
                    .font(.system(size: 12))
                    .foregroundColor(.brandMuted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer()
        }
        .padding(14)
        .background(Color.white.opacity(0.9))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Color.cardStroke, lineWidth: 1))
    }
}

private struct StatusPill: View {
    let status: WatchdogStatus

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(color)
                .frame(width: 8, height: 8)
            Text(status.title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(color)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(color.opacity(0.12))
        .clipShape(Capsule())
    }

    private var color: Color {
        switch status {
        case .online: return Color(red: 0.10, green: 0.62, blue: 0.34)
        case .recovering, .starting: return Color(red: 0.92, green: 0.55, blue: 0.12)
        case .offline: return Color(red: 0.84, green: 0.22, blue: 0.25)
        case .unconfigured: return .gray
        case .stopped: return .brandMuted
        }
    }
}