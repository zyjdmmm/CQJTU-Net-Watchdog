import SwiftUI
import UIKit

extension WatchdogModel.NetState {
    var tint: Color {
        switch self {
        case .online: return .green
        case .recovering: return .orange
        case .offline: return .red
        case .unconfigured: return .yellow
        case .starting: return .blue
        case .stopped: return .gray
        }
    }

    var symbol: String {
        switch self {
        case .online: return "checkmark.shield.fill"
        case .recovering: return "arrow.triangle.2.circlepath"
        case .offline: return "wifi.slash"
        case .unconfigured: return "gearshape.fill"
        case .starting: return "hourglass"
        case .stopped: return "stop.circle.fill"
        }
    }
}

extension View {
    func watchdogCard() -> some View {
        self
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(uiColor: .secondarySystemGroupedBackground))
            .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
    }
}

struct ContentView: View {
    @EnvironmentObject var model: WatchdogModel
    @State private var errorText = ""
    @State private var showAdvanced = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    headerCard
                    statusCard
                    settingsCard
                    actionsCard
                    helpCard
                }
                .padding(16)
            }
            .background(Color(uiColor: .systemGroupedBackground).ignoresSafeArea())
            .navigationTitle("网络看门狗")
            .navigationBarTitleDisplayMode(.inline)
            .task {
                await model.requestNotifications()
                model.autoStartIfNeeded()
            }
        }
    }

    private var headerCard: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("重庆交通大学网络看门狗")
                .font(.title2.bold())
            Text("iOS 版 · 自动重连与账号设置")
                .font(.subheadline)
                .foregroundColor(.secondary)
            Text("版本 2.0 · 账号密码只保存在本机，密码存入系统钥匙串；发布版不包含任何人的账号密码。")
                .font(.caption)
                .foregroundColor(.secondary)
        }
        .watchdogCard()
    }

    private var statusCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Image(systemName: model.state.symbol)
                    .font(.title2)
                    .foregroundColor(model.state.tint)
                    .frame(width: 36, height: 36)
                    .background(model.state.tint.opacity(0.14))
                    .clipShape(Circle())
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.state.title)
                        .font(.title3.bold())
                        .foregroundColor(model.state.tint)
                    Text(model.detail)
                        .font(.footnote)
                        .foregroundColor(.secondary)
                }
                Spacer()
                Text(model.isRunning ? "运行中" : "已停止")
                    .font(.caption.bold())
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background((model.isRunning ? Color.green : Color.gray).opacity(0.16))
                    .foregroundColor(model.isRunning ? .green : .gray)
                    .clipShape(Capsule())
            }

            Divider()

            HStack {
                statItem("本机 Wi-Fi IP", model.localIP)
                Divider().frame(height: 32)
                statItem("最近检测", model.lastCheck)
                Divider().frame(height: 32)
                statItem("自动恢复", "\(model.recoveries) 次")
            }
            if model.lastRecover != "--" {
                Text("最近恢复：\(model.lastRecover)")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
        }
        .watchdogCard()
    }

    private func statItem(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(.caption2)
                .foregroundColor(.secondary)
            Text(value)
                .font(.footnote.monospacedDigit())
                .lineLimit(1)
                .minimumScaleFactor(0.7)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var settingsCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("账号设置")
                .font(.headline)

            TextField("校园网账号", text: $model.account)
                .textFieldStyle(.roundedBorder)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.asciiCapable)

            SecureField("上网密码", text: $model.password)
                .textFieldStyle(.roundedBorder)

            HStack {
                Text("运营商")
                Spacer()
                Picker("运营商", selection: $model.isp) {
                    ForEach(ISP.allCases) { item in
                        Text(item.label).tag(item)
                    }
                }
                .pickerStyle(.menu)
            }

            Text("与学校门户登录页一致：电信 @telecom、移动 @cmcc、联通 @unicom、校园网（无后缀）。选择会保存在本机并用于登录。")
                .font(.caption)
                .foregroundColor(.secondary)

            DisclosureGroup("高级：手动覆盖 AC 参数（一般留空，自动动态提取）", isExpanded: $showAdvanced) {
                VStack(alignment: .leading, spacing: 8) {
                    TextField("wlan_ac_ip（留空=自动提取）", text: $model.acIp)
                        .textFieldStyle(.roundedBorder)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("wlan_ac_name（留空=自动提取）", text: $model.acName)
                        .textFieldStyle(.roundedBorder)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
                .padding(.top, 6)
            }

            if !errorText.isEmpty {
                Text(errorText)
                    .font(.footnote)
                    .foregroundColor(.red)
            }

            HStack(spacing: 10) {
                Button {
                    saveAndStart(onlySave: false)
                } label: {
                    Label(model.isRunning ? "保存并应用" : "保存并启动看门狗", systemImage: "play.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)

                Button {
                    withAnimation { model.stop() }
                } label: {
                    Label("停止", systemImage: "stop.fill")
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .disabled(!model.isRunning)
            }

            Button {
                saveAndStart(onlySave: true)
            } label: {
                Text("仅保存设置")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
        }
        .watchdogCard()
    }

    private var actionsCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("手动操作")
                .font(.headline)

            Button {
                model.reconnectNow()
            } label: {
                Label("立即重连（按需注销 -> 动态 AC 登录）", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)

            Button {
                UIApplication.shared.open(PortalClient.portalURL)
            } label: {
                Label("打开校园网门户（手动兜底）", systemImage: "safari")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .controlSize(.large)
        }
        .watchdogCard()
    }

    private var helpCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("使用帮助")
                .font(.headline)
            Text("1. 只认一个标准：https://www.baidu.com 真实可达。断线或恢复时会弹出本地通知。")
                .font(.footnote)
            Text("2. 恢复流程：确认 Wi-Fi IP -> 不跟随重定向探测门户跳转并动态提取 wlanacip/wlanacname/wlanuserip -> 请求 /drcom/chkstatus；仅门户显示在线但百度不通（假死会话）或登录提示会话冲突时才先注销 -> 按“手动覆盖 → 动态提取 → 空值直连 → 旧 Wi-Fi AC 兜底”的顺序登录 -> 验证百度真正可达。")
                .font(.footnote)
            Text("3. 必须连接 cqjtu-wlan；若系统提示此 Wi-Fi 无法访问互联网，请选择保持连接。")
                .font(.footnote)
            Text("4. iOS 限制：切到后台后系统会暂停定时循环，本应用通过系统后台刷新（时机由 iOS 决定）和回到前台时自动恢复。需要持续看护时请保持应用在前台；手动兜底可点上方“打开校园网门户”。")
                .font(.footnote)
                .foregroundColor(.secondary)
        }
        .watchdogCard()
    }

    private func saveAndStart(onlySave: Bool) {
        errorText = ""
        let acc = model.account.trimmingCharacters(in: .whitespacesAndNewlines)
        if acc.isEmpty {
            errorText = "请填写校园网账号"
            return
        }
        if model.password.isEmpty {
            errorText = "请填写上网密码"
            return
        }
        model.account = acc
        model.saveSettings()
        if onlySave {
            return
        }
        Task {
            await model.requestNotifications()
            model.start()
        }
    }
}