import Foundation
import UIKit
import UserNotifications

@MainActor
final class WatchdogModel: ObservableObject {
    enum NetState: String {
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
            case .recovering: return "正在恢复"
            case .offline: return "已断开"
            case .unconfigured: return "未配置账号"
            }
        }
    }

    @Published var state: NetState = .stopped
    @Published var detail: String = "看门狗未运行"
    @Published var localIP: String = "--"
    @Published var lastCheck: String = "--"
    @Published var lastRecover: String = "--"
    @Published var recoveries: Int = 0

    @Published var account: String
    @Published var password: String
    @Published var isp: ISP
    @Published var acIp: String
    @Published var acName: String
    @Published var logDisconnects: Bool
    @Published var disconnectLogText: String = ""

    @Published var isRunning: Bool = false

    static let projectURL = "https://github.com/zyjdmmm/CQJTU-Net-Watchdog"

    private var loopTask: Task<Void, Never>?
    private var outageAnnounced = false
    private var wasOnline = false
    private var outageDisconnectLogged = false
    private var lastManualActionAt: Date?

    init() {
        let d = UserDefaults.standard
        account = d.string(forKey: "account") ?? ""
        password = KeychainStore.read("password")
        isp = ISP.normalize(d.string(forKey: "isp") ?? "telecom")
        acIp = d.string(forKey: "ac_ip") ?? ""
        acName = d.string(forKey: "ac_name") ?? ""
        if d.object(forKey: "log_disconnects") == nil {
            logDisconnects = true
        } else {
            logDisconnects = d.bool(forKey: "log_disconnects")
        }
        disconnectLogText = Self.readDisconnectLog(limit: 200)
    }

    var isConfigured: Bool {
        !account.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty
    }

    var config: PortalConfig {
        PortalConfig(
            account: account.trimmingCharacters(in: .whitespacesAndNewlines),
            password: password,
            isp: isp,
            acIp: acIp,
            acName: acName
        )
    }

    func saveSettings() {
        let d = UserDefaults.standard
        d.set(account.trimmingCharacters(in: .whitespacesAndNewlines), forKey: "account")
        d.set(isp.rawValue, forKey: "isp")
        d.set(acIp.trimmingCharacters(in: .whitespacesAndNewlines), forKey: "ac_ip")
        d.set(acName.trimmingCharacters(in: .whitespacesAndNewlines), forKey: "ac_name")
        d.set(logDisconnects, forKey: "log_disconnects")
        KeychainStore.save(password, for: "password")
    }

    func noteManualPortalOpen() {
        lastManualActionAt = Date()
    }

    func loadDisconnectLog() {
        disconnectLogText = Self.readDisconnectLog(limit: 200)
    }

    private static var disconnectLogURL: URL {
        let dir = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return dir.appendingPathComponent("disconnect_events.log")
    }

    private static let disconnectLogHeader =
        "# 运营商主动断线日志（仅记录看门狗运行期间、网络链路正常但被运营商断开的时刻）\n"

    private static func readDisconnectLog(limit: Int) -> String {
        guard let content = try? String(contentsOf: disconnectLogURL, encoding: .utf8) else {
            return ""
        }
        let entries = content
            .split(separator: "\n")
            .map(String.init)
            .filter {
                let t = $0.trimmingCharacters(in: .whitespaces)
                return !t.isEmpty && !t.hasPrefix("#")
            }
        return entries.suffix(max(1, limit)).joined(separator: "\n")
    }

    private static func appendDisconnectLine(_ line: String) {
        let fm = FileManager.default
        let url = disconnectLogURL
        if !fm.fileExists(atPath: url.path) {
            try? (disconnectLogHeader + line + "\n").write(to: url, atomically: true, encoding: .utf8)
            return
        }
        guard let handle = try? FileHandle(forWritingTo: url) else { return }
        defer { try? handle.close() }
        if let data = (line + "\n").data(using: .utf8) {
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: data)
        }
    }

    /// Only called on an online -> offline transition while a usable Wi-Fi IP
    /// still exists.  Explicit stop / manual portal logout within 180 s and
    /// physical Wi-Fi loss are never recorded as operator disconnects.
    private func recordOperatorDisconnectIfNeeded(ip: String) {
        guard wasOnline, !outageDisconnectLogged else { return }
        outageDisconnectLogged = true
        wasOnline = false
        if let t = lastManualActionAt, Date().timeIntervalSince(t) < 180 {
            return
        }
        guard logDisconnects else { return }
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        let safeIP = ip.trimmingCharacters(in: .whitespacesAndNewlines)
        let line = "\(f.string(from: Date()))  运营商主动断开连接（Wi-Fi 仍连接，IP \(safeIP.isEmpty ? "未知" : safeIP)；看门狗检测到外网不可达）"
        Self.appendDisconnectLine(line)
        loadDisconnectLog()
    }

    func requestNotifications() async {
        do {
            _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        } catch {
            // Notification permission is optional; status is still visible in the app.
        }
    }

    func autoStartIfNeeded() {
        if UserDefaults.standard.bool(forKey: "want_running"), isConfigured {
            start()
        }
    }

    func start() {
        saveSettings()
        guard isConfigured else {
            state = .unconfigured
            detail = "请先填写账号密码并选择运营商"
            return
        }
        UserDefaults.standard.set(true, forKey: "want_running")
        guard !isRunning else { return }
        isRunning = true
        loopTask?.cancel()
        loopTask = Task { [weak self] in
            await self?.runLoop()
        }
    }

    func stop() {
        lastManualActionAt = Date()
        wasOnline = false
        outageDisconnectLogged = false
        UserDefaults.standard.set(false, forKey: "want_running")
        loopTask?.cancel()
        loopTask = nil
        isRunning = false
        outageAnnounced = false
        state = .stopped
        detail = "看门狗已停止"
    }

    private func runLoop() async {
        state = .starting
        detail = "正在检测网络…"
        while !Task.isCancelled {
            await performCheck(allowRecovery: true)
            if Task.isCancelled { break }
            try? await Task.sleep(nanoseconds: 5_000_000_000)
        }
    }

    /// Called by iOS background app refresh (opportunistic, not guaranteed by iOS).
    func backgroundRefresh() async {
        guard isConfigured else { return }
        await performCheck(allowRecovery: true)
    }

    func reconnectNow() {
        Task { [weak self] in
            guard let self else { return }
            guard self.isConfigured else {
                self.state = .unconfigured
                self.detail = "请先填写账号密码并选择运营商"
                return
            }
            self.saveSettings()
            await self.performCheck(allowRecovery: true, forceRecovery: true)
        }
    }

    private func timeString() -> String {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f.string(from: Date())
    }

    private func performCheck(allowRecovery: Bool, forceRecovery: Bool = false) async {
        guard isConfigured else {
            state = .unconfigured
            detail = "请先填写账号密码并选择运营商"
            return
        }
        let ip = PortalClient.localWifiIP()
        localIP = ip.isEmpty ? "--" : ip
        lastCheck = timeString()

        if forceRecovery {
            guard !ip.isEmpty else {
                // Physical Wi-Fi link gone: not an operator-side disconnect.
                wasOnline = false
                outageDisconnectLogged = false
                state = .offline
                detail = "未找到 Wi-Fi IP，请确认已连接 cqjtu-wlan"
                return
            }
            state = .recovering
            detail = "正在手动重连（\(isp.title)）…"
            let ok = await PortalClient.recover(config: config)
            if Task.isCancelled { return }
            if ok {
                if outageAnnounced {
                    markOnline(didRecover: true)
                } else {
                    state = .online
                    detail = "手动重连成功，百度已可达"
                    lastCheck = timeString()
                }
            } else {
                if !outageAnnounced {
                    outageAnnounced = true
                    sendNotification(title: "网络已断开", body: "检测到校园网断开，正在自动重连…")
                }
                state = .offline
                detail = "重连失败，将继续自动重试"
            }
            return
        }

        if await PortalClient.checkOnline() {
            markOnline()
            return
        }

        if ip.isEmpty {
            // No usable Wi-Fi IP: user disconnected Wi-Fi / left the AP.
            wasOnline = false
            outageDisconnectLogged = false
        } else {
            // Wi-Fi is still connected with an IP: an online -> offline
            // transition is recorded as an operator-side disconnect.
            recordOperatorDisconnectIfNeeded(ip: ip)
        }

        if !outageAnnounced {
            outageAnnounced = true
            sendNotification(title: "网络已断开", body: "检测到校园网断开，正在自动重连…")
        }
        guard allowRecovery else {
            state = .offline
            detail = "网络不可达"
            return
        }
        guard !ip.isEmpty else {
            state = .offline
            detail = "未找到 Wi-Fi IP，请确认已连接 cqjtu-wlan"
            return
        }
        state = .recovering
        detail = "正在注销并重新登录（\(isp.title)）…"
        let ok = await PortalClient.recover(config: config)
        if Task.isCancelled { return }
        if ok {
            markOnline(didRecover: true)
        } else {
            state = .offline
            detail = "自动重连失败，将继续重试"
        }
    }

    private func markOnline(didRecover: Bool = false) {
        let wasOutage = outageAnnounced
        outageAnnounced = false
        wasOnline = true
        outageDisconnectLogged = false
        state = .online
        lastCheck = timeString()
        if didRecover || wasOutage {
            recoveries += 1
            lastRecover = timeString()
            detail = "自动重连成功，百度已可达"
            sendNotification(title: "网络已恢复", body: "校园网已重新连接，现在可以正常上网。")
        } else {
            detail = "百度真实可达"
        }
    }

    private func sendNotification(title: String, body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        let req = UNNotificationRequest(
            identifier: UUID().uuidString,
            content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: 0.2, repeats: false)
        )
        UNUserNotificationCenter.current().add(req)
    }
}