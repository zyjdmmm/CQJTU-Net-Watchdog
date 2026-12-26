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
    @State private var showLogSheet = false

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
            .sheet(isPresented: $showLogSheet) {
                disconnectLogSheet
            }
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
            Text("版本 2.4 · 账号密码只保存在本机，密码存入系统钥匙串；发布版不包含任何人的账号密码。")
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

            TextField("教工号或学号", text: $model.account)
                .textFieldStyle(.roundedBorder)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.asciiCapable)

            SecureField("初始密码为身份证后6位", text: $model.password)
                .textFieldStyle(.roundedBorder)

            Text("账号填教工号或学号；初始密码为身份证后6位。")
                .font(.caption)
                .foregroundColor(.secondary)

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

            Toggle("记录运营商断线日志", isOn: $model.logDisconnects)

            Button {
                model.loadDisconnectLog()
                showLogSheet = true
            } label: {
                Text("查看断线日志")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)

            Text("仅记录看门狗运行期间、Wi-Fi 仍连接但被运营商主动断开的时刻；手动停止、注销或断开 Wi-Fi 不记录。")
                .font(.caption)
                .foregroundColor(.secondary)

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
                Label("立即重连", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)

            Button {
                model.noteManualPortalOpen()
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
            Text("1. 填好账号、密码并选择运营商后保存。看门狗会自动检测网络并在掉线时重连，断线和恢复都会弹出通知。")
                .font(.footnote)
            Text("2. 必须连接校园网 Wi-Fi（cqjtu-wlan）；若系统提示此 Wi-Fi 无法访问互联网，请选择保持连接。")
                .font(.footnote)
            Text("3. 自动恢复失败时，可点上方“打开校园网门户”手动注销再登录；一直失败请核对账号、密码和运营商。")
                .font(.footnote)
            Text("4. iOS 切到后台后会暂停定时检测，回到前台会自动恢复；需要持续看护时请保持应用在前台。")
                .font(.footnote)
                .foregroundColor(.secondary)
            Divider()
            Text("断线日志")
                .font(.subheadline.bold())
            Text("在账号设置中开启“记录运营商断线日志”后，只记录看门狗运行期间、Wi-Fi 仍然连接但被运营商主动断开的时刻；手动停止、注销或断开 Wi-Fi 不记录。")
                .font(.footnote)
            Text("关于项目")
                .font(.subheadline.bold())
            if let url = URL(string: WatchdogModel.projectURL) {
                Link(destination: url) {
                    Text(WatchdogModel.projectURL)
                        .font(.footnote)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .watchdogCard()
    }

    private var disconnectLogSheet: some View {
        NavigationStack {
            ScrollView {
                Text(model.disconnectLogText.isEmpty ? "暂无运营商主动断线记录" : model.disconnectLogText)
                    .font(.footnote.monospacedDigit())
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(16)
            }
            .navigationTitle("运营商断线日志")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("关闭") { showLogSheet = false }
                }
            }
        }
    }

    private func saveAndStart(onlySave: Bool) {
        errorText = ""
        let acc = model.account.trimmingCharacters(in: .whitespacesAndNewlines)
        if acc.isEmpty {
            errorText = "请填写账号（教工号或学号）"
            return
        }
        if model.password.isEmpty {
            errorText = "请填写密码（初始密码为身份证后6位）"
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