import Foundation
import Darwin

enum ISP: String, CaseIterable, Identifiable {
    case telecom
    case cmcc
    case unicom
    case campus

    var id: String { rawValue }

    var title: String {
        switch self {
        case .telecom: return "电信"
        case .cmcc: return "移动"
        case .unicom: return "联通"
        case .campus: return "校园网"
        }
    }

    /// Label shown in the operator picker, mirrors the school portal options.
    var label: String {
        switch self {
        case .telecom: return "电信（@telecom）"
        case .cmcc: return "移动（@cmcc）"
        case .unicom: return "联通（@unicom）"
        case .campus: return "校园网（无后缀）"
        }
    }

    /// Portal account suffix. Empty for the campus network option.
    var suffix: String {
        switch self {
        case .telecom: return "@telecom"
        case .cmcc: return "@cmcc"
        case .unicom: return "@unicom"
        case .campus: return ""
        }
    }

    static func normalize(_ raw: String) -> ISP {
        var v = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        while v.hasPrefix("@") { v.removeFirst() }
        switch v {
        case "cmcc", "移动":
            return .cmcc
        case "unicom", "cu", "联通":
            return .unicom
        case "campus", "none", "default", "校园网", "无后缀":
            return .campus
        default:
            return .telecom
        }
    }
}

struct PortalConfig: Equatable {
    var account: String
    var password: String
    var isp: ISP
    var acIp: String
    var acName: String

    static let defaultAcIp = "172.30.20.254"
    static let defaultAcName = "Ruijie_Ac_e7b008"

    var effectiveAcIp: String {
        let v = acIp.trimmingCharacters(in: .whitespacesAndNewlines)
        return v.isEmpty ? Self.defaultAcIp : v
    }

    var effectiveAcName: String {
        let v = acName.trimmingCharacters(in: .whitespacesAndNewlines)
        return v.isEmpty ? Self.defaultAcName : v
    }
}

struct PortalClient {
    static let portalHost = "172.19.7.17"
    static let portalURL = URL(string: "http://172.19.7.17/")!
    static let loginEndpoint = "http://172.19.7.17:801/eportal/portal/login"
    static let logoutEndpoint = "http://172.19.7.17:801/eportal/portal/logout"
    static let baiduURL = URL(string: "https://www.baidu.com/")!

    static let userAgent =
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 " +
        "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    static let loginUA = userAgent + "|sw:390|sh:844|dpr:3.000000"

    private static let session: URLSession = {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 8
        cfg.timeoutIntervalForResource = 12
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        cfg.httpShouldSetCookies = false
        cfg.waitsForConnectivity = false
        return URLSession(configuration: cfg)
    }()

    private static func enc(_ value: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
    }

    private static func query(_ params: [(String, String)]) -> String {
        params.map { "\(enc($0.0))=\(enc($0.1))" }.joined(separator: "&")
    }

    private static func makeRequest(_ url: URL, referer: String? = nil, timeout: TimeInterval = 8) -> URLRequest {
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: timeout)
        req.setValue(userAgent, forHTTPHeaderField: "User-Agent")
        req.setValue("*/*", forHTTPHeaderField: "Accept")
        if let referer = referer {
            req.setValue(referer, forHTTPHeaderField: "Referer")
        }
        return req
    }

    static func manualPageURL(ip: String, acIp: String, acName: String) -> String {
        let safeIp = ip.isEmpty ? "0.0.0.0" : ip
        let safeAcIp = acIp.trimmingCharacters(in: .whitespaces).isEmpty ? PortalConfig.defaultAcIp : acIp.trimmingCharacters(in: .whitespaces)
        let safeAcName = acName.trimmingCharacters(in: .whitespaces).isEmpty ? PortalConfig.defaultAcName : acName.trimmingCharacters(in: .whitespaces)
        return "http://\(portalHost)/a79.htm?wlanuserip=\(enc(safeIp))&wlanacip=\(enc(safeAcIp))&wlanacname=\(enc(safeAcName))"
    }

    static func buildLogoutURL(ip: String) -> String {
        let params: [(String, String)] = [
            ("callback", "dr\(Int.random(in: 1001...1999))"),
            ("login_method", "1"),
            ("user_account", "drcom"),
            ("user_password", "123"),
            ("ac_logout", "1"),
            ("register_mode", "1"),
            ("wlan_user_ip", ip),
            ("wlan_user_ipv6", ""),
            ("wlan_vlan_id", "1"),
            ("wlan_user_mac", "000000000000"),
            ("wlan_ac_ip", ""),
            ("wlan_ac_name", ""),
            ("jsVersion", "4.2.2"),
            ("v", String(Int.random(in: 500...9999))),
            ("lang", "zh")
        ]
        return logoutEndpoint + "?" + query(params)
    }

    static func buildLoginURL(config: PortalConfig, ip: String) -> String? {
        let account = config.account.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !account.isEmpty, !config.password.isEmpty, !ip.isEmpty else { return nil }
        let params: [(String, String)] = [
            ("callback", "dr1006"),
            ("login_method", "1"),
            ("user_account", ",0,\(account)\(config.isp.suffix)"),
            ("user_password", config.password),
            ("wlan_user_ip", ip),
            ("wlan_user_ipv6", ""),
            ("wlan_user_mac", "000000000000"),
            ("wlan_vlan_id", "0"),
            ("wlan_ac_ip", config.effectiveAcIp),
            ("wlan_ac_name", config.effectiveAcName),
            ("mac_type", "0"),
            ("UA", loginUA),
            ("jsVersion", "4.2.2"),
            ("terminal_type", "1"),
            ("lang", "zh-cn"),
            ("v", String(Int.random(in: 500...9999))),
            ("lang", "zh")
        ]
        let s = loginEndpoint + "?" + query(params)
        return URL(string: s) == nil ? nil : s
    }

    static func isUsableIP(_ ip: String) -> Bool {
        let parts = ip.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4, parts.allSatisfy({ $0 >= 0 && $0 <= 255 }) else { return false }
        if parts[0] == 0 || parts[0] == 127 || parts[0] == 169 || parts[0] == 224 || parts[0] == 255 {
            return false
        }
        if parts[0] == 198 && (parts[1] == 18 || parts[1] == 19) { return false }
        if parts[0] == 100 && (64...127).contains(parts[1]) { return false }
        return true
    }

    /// Physical Wi-Fi IPv4 (en0), never Clash/TUN fake-IP ranges.
    static func localWifiIP() -> String {
        var fallback = ""
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0 else { return "" }
        defer { freeifaddrs(ifaddr) }
        var ptr = ifaddr
        while let p = ptr {
            defer { ptr = p.pointee.ifa_next }
            let flags = Int32(p.pointee.ifa_flags)
            guard (flags & IFF_UP) != 0, (flags & IFF_LOOPBACK) == 0 else { continue }
            guard let addr = p.pointee.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET) else { continue }
            let name = String(cString: p.pointee.ifa_name)
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            let rc = getnameinfo(
                addr,
                socklen_t(addr.pointee.sa_len),
                &host,
                socklen_t(host.count),
                nil,
                0,
                NI_NUMERICHOST
            )
            guard rc == 0 else { continue }
            let ip = String(cString: host)
            guard isUsableIP(ip) else { continue }
            if name == "en0" { return ip }
            if name.hasPrefix("en") && fallback.isEmpty { fallback = ip }
        }
        return fallback
    }

    static func checkOnline() async -> Bool {
        let req = makeRequest(baiduURL, timeout: 5)
        do {
            let (data, resp) = try await session.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return false }
            let text = String(data: data, encoding: .utf8)?.lowercased() ?? ""
            return text.contains("baidu")
        } catch {
            return false
        }
    }

    static func logout(ip: String) async -> Bool {
        guard let url = URL(string: buildLogoutURL(ip: ip)) else { return false }
        let req = makeRequest(url, referer: portalURL.absoluteString, timeout: 8)
        do {
            let (_, resp) = try await session.data(for: req)
            return (resp as? HTTPURLResponse)?.statusCode == 200
        } catch {
            return false
        }
    }

    static func login(config: PortalConfig, ip: String) async -> Bool {
        guard let urlString = buildLoginURL(config: config, ip: ip),
              let url = URL(string: urlString) else { return false }
        let referer = manualPageURL(ip: ip, acIp: config.effectiveAcIp, acName: config.effectiveAcName)
        let req = makeRequest(url, referer: referer, timeout: 10)
        do {
            let (_, resp) = try await session.data(for: req)
            return (resp as? HTTPURLResponse)?.statusCode == 200
        } catch {
            return false
        }
    }

    /// Real logout -> real login (AC params + selected ISP) -> verify baidu reachable.
    static func recover(config: PortalConfig) async -> Bool {
        guard !Task.isCancelled else { return false }
        let ip = localWifiIP()
        guard !ip.isEmpty else { return false }
        _ = await logout(ip: ip)
        try? await Task.sleep(nanoseconds: 400_000_000)
        _ = await login(config: config, ip: ip)
        let deadline = Date().addingTimeInterval(25)
        while Date() < deadline {
            if Task.isCancelled { return false }
            if await checkOnline() { return true }
            try? await Task.sleep(nanoseconds: 1_200_000_000)
        }
        return false
    }

    static func redact(_ url: String) -> String {
        var s = url
        let patterns: [(String, String)] = [
            "(user_password|password|upass)=([^&]*)",
            "(user_account)=([^&]*)"
        ]
        for (pattern, replacement) in patterns {
            if let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) {
                let range = NSRange(s.startIndex..<s.endIndex, in: s)
                s = regex.stringByReplacingMatches(in: s, options: [], range: range, withTemplate: replacement)
            }
        }
        return s
    }
}