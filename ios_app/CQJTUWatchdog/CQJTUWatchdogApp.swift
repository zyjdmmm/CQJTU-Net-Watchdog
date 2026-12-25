import SwiftUI
import BackgroundTasks

@main
@MainActor
struct CQJTUWatchdogApp: App {
    @StateObject private var model = WatchdogModel()
    @Environment(\.scenePhase) private var scenePhase

    private static let refreshTaskID = "com.cqjtu.watchdog.refresh"

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(model)
        }
        .onChange(of: scenePhase) { phase in
            if phase == .background {
                Self.scheduleRefresh()
            }
        }
        .backgroundTask(.appRefresh(Self.refreshTaskID)) {
            await model.backgroundRefresh()
            Self.scheduleRefresh()
        }
    }

    static func scheduleRefresh() {
        let request = BGAppRefreshTaskRequest(identifier: refreshTaskID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }
}