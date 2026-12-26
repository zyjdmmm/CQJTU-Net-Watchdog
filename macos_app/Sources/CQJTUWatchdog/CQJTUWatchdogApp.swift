import AppKit
import ServiceManagement
import SwiftUI
import UserNotifications

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    private let model = WatchdogModel()
    private var window: NSWindow?
    private var statusItem: NSStatusItem?
    private var statusMenuItem: NSMenuItem?
    private var loginItem: NSMenuItem?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        UNUserNotificationCenter.current().delegate = self
        model.onStatusChanged = { [weak self] in
            self?.refreshStatusItem()
        }
        setupStatusBar()
        showMainWindow()
        model.autoStartIfNeeded()
        refreshStatusItem()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow()
        return true
    }

    private func setupStatusBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
            button.image = statusImage()
            button.imagePosition = .imageOnly
            button.toolTip = "重庆交通大学网络看门狗"
        }

        let menu = NSMenu()
        let status = NSMenuItem(title: "状态：加载中", action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        statusMenuItem = status
        menu.addItem(.separator())

        let open = NSMenuItem(title: "打开主窗口", action: #selector(openMainWindow), keyEquivalent: "")
        open.target = self
        menu.addItem(open)

        let reconnect = NSMenuItem(title: "立即重连", action: #selector(reconnectNow), keyEquivalent: "")
        reconnect.target = self
        menu.addItem(reconnect)
        menu.addItem(.separator())

        let login = NSMenuItem(title: "开机启动", action: #selector(toggleLoginItem(_:)), keyEquivalent: "")
        login.target = self
        login.state = launchAtLoginEnabled ? .on : .off
        loginItem = login
        menu.addItem(login)

        let project = NSMenuItem(title: "打开项目主页", action: #selector(openProject), keyEquivalent: "")
        project.target = self
        menu.addItem(project)
        menu.addItem(.separator())

        let quit = NSMenuItem(title: "退出", action: #selector(quitApp), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)

        item.menu = menu
        statusItem = item
    }

    private func statusImage() -> NSImage? {
        let config = NSImage.SymbolConfiguration(pointSize: 15, weight: .semibold)
        let image = NSImage(systemSymbolName: "shield.fill", accessibilityDescription: "网络看门狗")?
            .withSymbolConfiguration(config)
        image?.isTemplate = true
        return image
    }

    private var launchAtLoginEnabled: Bool {
        if #available(macOS 13.0, *) {
            return SMAppService.mainApp.status == .enabled
        }
        return false
    }

    private func refreshStatusItem() {
        let ipSuffix = model.localIP.isEmpty ? "" : " · \(model.localIP)"
        statusMenuItem?.title = "状态：\(model.status.title)\(ipSuffix)"
        loginItem?.state = launchAtLoginEnabled ? .on : .off
        statusItem?.button?.contentTintColor = statusColor(model.status)
        statusItem?.button?.toolTip = "重庆交通大学网络看门狗 · \(model.status.title)"
    }

    private func statusColor(_ status: WatchdogStatus) -> NSColor {
        switch status {
        case .online: return .systemGreen
        case .recovering, .starting: return .systemOrange
        case .offline: return .systemRed
        case .unconfigured: return .systemGray
        case .stopped: return .secondaryLabelColor
        }
    }

    private func showMainWindow() {
        if window == nil {
            let host = NSHostingController(rootView: ContentView().environmentObject(model))
            let w = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 840, height: 660),
                styleMask: [.titled, .closable, .miniaturizable],
                backing: .buffered,
                defer: false
            )
            w.title = "重庆交通大学网络看门狗"
            w.contentViewController = host
            w.isReleasedWhenClosed = false
            w.center()
            window = w
        }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }

    @objc private func openMainWindow() {
        showMainWindow()
    }

    @objc private func reconnectNow() {
        model.forceRecover()
    }

    @objc private func toggleLoginItem(_ sender: NSMenuItem) {
        let enable = sender.state != .on
        if #available(macOS 13.0, *) {
            do {
                if enable {
                    try SMAppService.mainApp.register()
                } else {
                    try SMAppService.mainApp.unregister()
                }
            } catch {
                let alert = NSAlert()
                alert.messageText = "无法修改开机启动"
                alert.informativeText = "请将应用移动到「应用程序」文件夹后再试。\n\(error.localizedDescription)"
                alert.alertStyle = .warning
                alert.runModal()
            }
        }
        refreshStatusItem()
    }

    @objc private func openProject() {
        if let url = URL(string: "https://github.com/zyjdmmm/CQJTU-Net-Watchdog") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func quitApp() {
        model.stop()
        NSApp.terminate(nil)
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .sound])
    }
}

@main
struct CQJTUWatchdogApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        Settings {
            EmptyView()
        }
    }
}