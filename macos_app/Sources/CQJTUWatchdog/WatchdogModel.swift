import AppKit
import Combine
import Foundation
import UserNotifications

enum WatchdogStatus: String {
    case stopped
    case starting
    case online
    case recovering
    case offline
    case unconfigured

    var title: String {
        switch self {
        case .stopped: return "已停止"
        case .starting: return "启动中"
        case .online: return "在线"
        case .recovering: return "恢复中"
        case .offline: return "已断开"
        case .unconfigured: return "未配置"
        }
    }
}

@MainActor
final class WatchdogModel: ObservableObject {
    @Published var account: String = ""
    @Published var password: String = ""
    @Published var isp: ISP = .telecom
    @Published var formMessage: String = ""

    @Published private(set) var status: WatchdogStatus = .stopped {
        didSet { onStatusChanged?() }
    }
    @Published private(set) var detail: String = "请先填写账号和密码并保存。"
    @Published private(set) var localIP: String = ""
    @Published private(set) var interfaceName: String = ""
    @Published private(set) var isWireless: Bool = false
    @Published private(set) var isRunning: Bool = false {
        didSet { onStatusChanged?() }
    }
    @Published private(set) var lastCheck: Date?
    @Published private(set) var lastRecover: Date?
    @Published private(set) var recoveries: Int = 0
    @Published private(set) var logEntries: [DisconnectEntry] = []

    var onStatusChanged: (() -> Void)?

    private enum Keys {
        static let account = "cqjtu.account"
        static let isp = "cqjtu.isp"
        static let wantRunning = "cqjtu.wantRunning"
    }

    private let defaults = UserDefaults.standard
    private var loopTask: Task<Void, Never>?
    private var manualTask: Task<Void, Never>?
    private var lastManualActionAt: Date?
    private var wasOnline = false
    private var hadOutage = false
    private var outageDisconnectLogged = false
    private var checking = false
    private var manualWorking = false

    init() {
        account = defaults.string(forKey: Keys.account) ?? ""
        isp = ISP.normalize(defaults.string(forKey: Keys.isp) ?? "telecom")
        password = KeychainStore.loadPassword()
        logEntries = DisconnectLog.loadEntries()
        if isConfigured {
            status = .stopped
            detail = "已保存账号，点击「保存并启动」开始运行"
        } else {
            status = .unconfigured
            detail = "请先填写账号和密码并保存"
        }
    }

    var isConfigured: Bool {
        !account.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty
    }

    var linkLabel: String {
        if localIP.isEmpty { return "未连接校园网" }
        let kind = isWireless ? "无线" : "有线"
        return "\(kind) · \(interfaceName.isEmpty ? "en0" : interfaceName)"
    }

    func config() -> PortalConfig {
        PortalConfig(account: account.trimmingCharacters(in: .whitespacesAndNewlines), password: password, isp: isp)
    }

    func saveAndStart() -> Bool {
        let trimmed = account.trimmingCharacters(in: .whitespacesAndNewlines)
        account = trimmed
        guard !trimmed.isEmpty, !password.isEmpty else {
            formMessage = "请先填写账号（教工号或学号）和密码（初始密码为身份证后 6 位）"
            status = .unconfigured
            detail = "账号或密码为空，尚未启动看门狗"
            return false
        }
        defaults.set(trimmed, forKey: Keys.account)
        defaults.set(isp.rawValue, forKey: Keys.isp)
        KeychainStore.savePassword(password)
        formMessage = ""
        start()
        return true
    }

    func autoStartIfNeeded() {
        if defaults.bool(forKey: Keys.wantRunning) && isConfigured {
            start()
        } else if isConfigured {
            status = .stopped
            detail = "已保存账号，点击「保存并启动」开始运行"
        } else {
            status = .unconfigured
            detail = "请先填写账号和密码并保存"
        }
    }

    func start() {
        guard isConfigured else {
            formMessage = "请先填写账号和密码"
            status = .unconfigured
            detail = "账号或密码为空，尚未启动看门狗"
            return
        }
        requestNotificationPermissionIfNeeded()
        defaults.set(true, forKey: Keys.wantRunning)
        isRunning = true
        status = .starting
        detail = "正在检查网络…"
        formMessage = ""
        loopTask?.cancel()
        loopTask = Task { [weak self] in
            await self?.runLoop()
        }
    }

    func stop() {
        lastManualActionAt = Date()
        wasOnline = false
        hadOutage = false
        outageDisconnectLogged = false
        defaults.set(false, forKey: Keys.wantRunning)
        loopTask?.cancel()
        loopTask = nil
        manualTask?.cancel()
        manualTask = nil
        manualWorking = false
        isRunning = false
        status = .stopped
        detail = "看门狗已停止（下次启动不会自动运行）"
    }

    func forceRecover() {
        guard isConfigured else {
            formMessage = "请先填写账号和密码"
            return
        }
        guard !manualWorking else { return }
        manualWorking = true
        lastManualActionAt = Date()
        let wasRunning = isRunning
        let savedConfig = config()
        status = .recovering
        detail = "正在手动重连…"
        formMessage = ""
        manualTask?.cancel()
        manualTask = Task { [weak self] in
            let info = PortalClient.localNetworkInfo()
            let ok: Bool
            if info.hasPhysicalLink {
                ok = await PortalClient.recover(config: savedConfig)
            } else {
                ok = false
            }
            guard let self = self else { return }
            self.manualWorking = false
            if Task.isCancelled { return }
            if ok {
                let fresh = PortalClient.localNetworkInfo()
                if fresh.hasPhysicalLink {
                    self.localIP = fresh.ip
                    self.interfaceName = fresh.interfaceName
                    self.isWireless = fresh.wireless
                }
                self.lastCheck = Date()
                self.status = .online
                self.wasOnline = true
                self.hadOutage = false
                self.outageDisconnectLogged = false
                self.recoveries += 1
                self.lastRecover = Date()
                self.detail = "已手动重连成功（本机 IP \(self.localIP)）"
                self.sendNotification(title: "网络已恢复", body: "手动重连成功（\(self.localIP)）。")
            } else {
                self.status = wasRunning ? .offline : .stopped
                self.detail = "手动重连未成功，请确认已连接校园网并检查账号密码"
            }
        }
    }

    func openPortalInBrowser() {
        lastManualActionAt = Date()
        NSWorkspace.shared.open(PortalClient.portalURL)
    }

    func reloadLog() {
        logEntries = DisconnectLog.loadEntries()
    }

    private func runLoop() async {
        while !Task.isCancelled {
            await checkOnce()
            if Task.isCancelled { break }
            do {
                try await Task.sleep(nanoseconds: 5_000_000_000)
            } catch {
                break
            }
        }
    }

    private func checkOnce() async {
        guard isRunning, !checking else { return }
        checking = true
        defer { checking = false }
        if Task.isCancelled { return }

        let info = PortalClient.localNetworkInfo()
        if Task.isCancelled || !isRunning { return }
        localIP = info.ip
        interfaceName = info.interfaceName
        isWireless = info.wireless
        lastCheck = Date()

        guard info.hasPhysicalLink else {
            wasOnline = false
            hadOutage = false
            outageDisconnectLogged = false
            status = .offline
            detail = "未检测到可用校园网 IP，等待网络恢复…"
            return
        }

        let online = await PortalClient.checkOnline()
        if Task.isCancelled || !isRunning { return }
        if online {
            let recovered = status == .recovering || (hadOutage && !wasOnline)
            status = .online
            wasOnline = true
            hadOutage = false
            outageDisconnectLogged = false
            if recovered {
                recoveries += 1
                lastRecover = Date()
                detail = "已自动重连成功（本机 IP \(info.ip)）"
                sendNotification(title: "网络已恢复", body: "已自动重连成功（\(info.ip)）。")
            } else {
                detail = "网络畅通，看门狗正在后台监控"
            }
            return
        }

        if wasOnline {
            recordOutage(ip: info.ip)
        }
        wasOnline = false
        hadOutage = true
        status = .recovering
        detail = "检测到断线，正在自动重连…"

        let ok = await PortalClient.recover(config: config())
        if Task.isCancelled || !isRunning { return }
        if ok {
            let fresh = PortalClient.localNetworkInfo()
            if fresh.hasPhysicalLink {
                localIP = fresh.ip
                interfaceName = fresh.interfaceName
                isWireless = fresh.wireless
            }
            lastCheck = Date()
            status = .online
            wasOnline = true
            hadOutage = false
            outageDisconnectLogged = false
            recoveries += 1
            lastRecover = Date()
            detail = "已自动重连成功（本机 IP \(localIP)）"
            sendNotification(title: "网络已恢复", body: "已自动重连成功（\(localIP)）。")
        } else {
            status = .offline
            detail = "自动重连失败，几秒后继续重试"
        }
    }

    private func recordOutage(ip: String) {
        guard wasOnline, !outageDisconnectLogged else { return }
        outageDisconnectLogged = true
        sendNotification(title: "网络已断开", body: "检测到运营商断开连接（\(ip)），正在自动重连。")
        if let t = lastManualActionAt, Date().timeIntervalSince(t) < 180 { return }
        DisconnectLog.append(date: Date(), detail: "运营商主动断开连接 · 本机 IP \(ip)")
        reloadLog()
    }

    private func requestNotificationPermissionIfNeeded() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    private func sendNotification(title: String, body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request, withCompletionHandler: nil)
    }
}