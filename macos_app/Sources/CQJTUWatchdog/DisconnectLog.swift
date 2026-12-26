import Foundation

struct DisconnectEntry: Identifiable, Equatable {
    let id: String
    let time: String
    let detail: String
}

enum TimeFormat {
    static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f
    }()

    static func full(_ date: Date?) -> String {
        guard let date = date else { return "—" }
        return formatter.string(from: date)
    }

    static func short(_ date: Date?) -> String {
        guard let date = date else { return "—" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "HH:mm:ss"
        return f.string(from: date)
    }
}

enum DisconnectLog {
    static let header = "# CQJTU Net Watchdog disconnect events (operator-triggered only)\n# format: yyyy-MM-dd HH:mm:ss  detail\n"

    static var directoryURL: URL {
        if let override = ProcessInfo.processInfo.environment["CQJTU_WATCHDOG_DATA_DIR"], !override.isEmpty {
            return URL(fileURLWithPath: override, isDirectory: true)
        }
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("CQJTU-Net-Watchdog", isDirectory: true)
    }

    static var fileURL: URL {
        directoryURL.appendingPathComponent("disconnect_events.log")
    }

    static func ensureFile() {
        let fm = FileManager.default
        let dir = directoryURL
        if !fm.fileExists(atPath: dir.path) {
            try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        }
        if !fm.fileExists(atPath: fileURL.path) {
            try? header.write(to: fileURL, atomically: true, encoding: .utf8)
        }
    }

    static func append(date: Date, detail: String) {
        ensureFile()
        let line = "\(TimeFormat.formatter.string(from: date))  \(detail)\n"
        guard let data = line.data(using: .utf8) else { return }
        if let handle = try? FileHandle(forWritingTo: fileURL) {
            defer { try? handle.close() }
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: data)
        }
    }

    static func loadEntries() -> [DisconnectEntry] {
        ensureFile()
        guard let text = try? String(contentsOf: fileURL, encoding: .utf8) else { return [] }
        var entries: [DisconnectEntry] = []
        for raw in text.split(whereSeparator: \.isNewline) {
            let line = String(raw).trimmingCharacters(in: .whitespacesAndNewlines)
            if line.isEmpty || line.hasPrefix("#") { continue }
            let parts = line.split(separator: " ", maxSplits: 2, omittingEmptySubsequences: true)
            guard parts.count >= 3 else { continue }
            let time = "\(parts[0]) \(parts[1])"
            let detail = String(parts[2])
            entries.append(DisconnectEntry(id: line, time: time, detail: detail))
        }
        return Array(entries.reversed())
    }
}