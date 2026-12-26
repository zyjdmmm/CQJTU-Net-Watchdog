import Foundation
import Darwin
import SystemConfiguration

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
        case .telecom: return "电信"
        case .cmcc: return "移动"
        case .unicom: return "联通"
        case .campus: return "校园网"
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
}

struct LocalNetworkInfo: Equatable {
    var ip: String = ""
    var interfaceName: String = ""
    var wireless: Bool = false

    var hasPhysicalLink: Bool { !ip.isEmpty }
}

struct PortalContext {
    var acIp = ""
    var acName = ""
    var userIp = ""
    var source = ""

    var hasAny: Bool { !acIp.isEmpty || !acName.isEmpty || !userIp.isEmpty }
}

struct LightProbe: Equatable {
    var online = false
    var portal = false
}

struct PortalProbe {
    var context: PortalContext
    var probeStatus: Int
    var portalStatus: Int
}

struct ChkStatus {
    var parsed = false
    var online = false
    var result = -1
    var ip = ""
    var account = ""
}

struct PortalResponse {
    var statusCode = 0
    var body = ""
    var conflict = false
}

struct PortalClient {
    static let portalHost = "172.19.7.17"
    static let portalURL = URL(string: "http://172.19.7.17/")!
    static let probe204URL = URL(string: "http://connect.rom.miui.com/generate_204")!
    static let loginEndpoint = "http://172.19.7.17:801/eportal/portal/login"
    static let logoutEndpoint = "http://172.19.7.17:801/eportal/portal/logout"
    static let baiduURL = URL(string: "https://www.baidu.com/")!

    // Legacy Wi-Fi AC: last fallback only for confirmed wireless access.
    static let legacyWifiAcIp = "172.30.20.254"
    static let legacyWifiAcName = "Ruijie_Ac_e7b008"

    static let userAgent =
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 " +
        "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
    static let loginUA = userAgent + "|sw:1440|sh:900|dpr:2.000000"

    /// Bypass any system HTTP proxy for portal and external probes.
    private static let session: URLSession = {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 8
        cfg.timeoutIntervalForResource = 12
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        cfg.httpShouldSetCookies = false
        cfg.connectionProxyDictionary = [:]
        cfg.waitsForConnectivity = false
        return URLSession(configuration: cfg)
    }()

    /// Reusable no-redirect, proxy-free session for the tiny generate_204 probe.
    private static let lightSession: URLSession = {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 2.5
        cfg.timeoutIntervalForResource = 3.5
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        cfg.httpShouldSetCookies = false
        cfg.connectionProxyDictionary = [:]
        cfg.waitsForConnectivity = false
        return URLSession(configuration: cfg, delegate: NoRedirectDelegate(), delegateQueue: nil)
    }()

    private static let portalMarkers = [
        "172.19.7.17", "a79.htm", "wlanacip", "wlanacname", "wlanuserip",
        "drcom", "eportal", "portal/login"
    ]
    private static let onlineConfirmDelay: UInt64 = 600_000_000
    private static let postLoginProbeGap: UInt64 = 550_000_000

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

    // MARK: - Dynamic portal context

    private static func decodePercent(_ raw: String) -> String {
        var s = raw.replacingOccurrences(of: "+", with: " ")
        s = s.replacingOccurrences(of: "&amp;", with: "&")
            .replacingOccurrences(of: "\\/", with: "/")
            .replacingOccurrences(of: "\\u0026", with: "&")
        return s.removingPercentEncoding ?? s
    }

    private static func regexMatches(_ pattern: String, _ text: String) -> [[String]] {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { return [] }
        let ns = text as NSString
        let matches = regex.matches(in: text, options: [], range: NSRange(location: 0, length: ns.length))
        return matches.map { m in
            (0..<m.numberOfRanges).map { idx in
                let r = m.range(at: idx)
                return r.location == NSNotFound ? "" : ns.substring(with: r)
            }
        }
    }

    private static func scanPortalText(_ raw: String, into out: inout PortalContext) {
        if raw.isEmpty { return }
        let text = decodePercent(raw)
        let pair = "(?i)[\"']?\\b(wlanacip|wlanacname|wlanuserip)\\b[\"']?\\s*[:=]\\s*[\"']?([^&\"'\\s<>?#\\\\,;]+)"
        let input = "(?is)<input\\b[^>]*\\bname\\s*=\\s*[\"']?(wlanacip|wlanacname|wlanuserip)[\"']?[^>]*\\bvalue\\s*=\\s*[\"']?([^\"'\\s>]+)"
        for row in regexMatches(pair, text) + regexMatches(input, text) {
            guard row.count >= 3 else { continue }
            let key = row[1].lowercased()
            let value = decodePercent(row[2]).trimmingCharacters(in: .whitespacesAndNewlines)
            if value.isEmpty { continue }
            switch key {
            case "wlanacip":
                if out.acIp.isEmpty { out.acIp = value }
            case "wlanacname":
                if out.acName.isEmpty { out.acName = value }
            case "wlanuserip":
                if out.userIp.isEmpty { out.userIp = value }
            default:
                break
            }
        }
    }

    static func extractPortalContext(location: String, body: String) -> PortalContext {
        var out = PortalContext()
        if !location.isEmpty {
            scanPortalText(location, into: &out)
            if out.hasAny { out.source = "location" }
        }
        if !body.isEmpty {
            var bodyCtx = PortalContext()
            scanPortalText(body, into: &bodyCtx)
            if out.acIp.isEmpty { out.acIp = bodyCtx.acIp }
            if out.acName.isEmpty { out.acName = bodyCtx.acName }
            if out.userIp.isEmpty { out.userIp = bodyCtx.userIp }
            if out.source.isEmpty && out.hasAny { out.source = "body" }
        }
        if !isValidIPv4(out.acIp) { out.acIp = "" }
        if !isValidIPv4(out.userIp) { out.userIp = "" }
        if let stop = out.acName.rangeOfCharacter(from: CharacterSet(charactersIn: "<>\"'\\").union(.whitespacesAndNewlines)) {
            out.acName = String(out.acName[..<stop.lowerBound])
        }
        if out.acName.count > 128 { out.acName = String(out.acName.prefix(128)) }
        return out
    }

    private static func mergeContext(_ dst: inout PortalContext, _ src: PortalContext, prefix: String) {
        var took = false
        if dst.acIp.isEmpty && !src.acIp.isEmpty { dst.acIp = src.acIp; took = true }
        if dst.acName.isEmpty && !src.acName.isEmpty { dst.acName = src.acName; took = true }
        if dst.userIp.isEmpty && !src.userIp.isEmpty { dst.userIp = src.userIp; took = true }
        if took && dst.source.isEmpty {
            dst.source = prefix + "_" + (src.source.isEmpty ? "body" : src.source)
        }
    }

    /// Ordered AC candidates: dynamic portal context -> empty (wired direct)
    /// -> legacy Wi-Fi AC (only for confirmed wireless). Manual overrides are
    /// ignored; AC parameters are always automatic.
    static func buildAcCandidates(config: PortalConfig, context: PortalContext, wireless: Bool) -> [(acIp: String, acName: String, source: String)] {
        var out: [(acIp: String, acName: String, source: String)] = []
        var seen = Set<String>()
        func add(_ ip: String, _ name: String, _ source: String) {
            let i = ip.trimmingCharacters(in: .whitespacesAndNewlines)
            let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
            if i.isEmpty && n.isEmpty && source != "empty" { return }
            let key = i + "\n" + n
            if seen.contains(key) { return }
            seen.insert(key)
            out.append((acIp: i, acName: n, source: source))
        }
        add(context.acIp, context.acName, "portal")
        add("", "", "empty")
        if wireless { add(legacyWifiAcIp, legacyWifiAcName, "legacy_wifi") }
        return out
    }

    // MARK: - URL builders

    static func manualPageURL(ip: String, acIp: String, acName: String) -> String {
        let safeIp = ip.trimmingCharacters(in: .whitespacesAndNewlines)
        let safeAcIp = acIp.trimmingCharacters(in: .whitespacesAndNewlines)
        let safeAcName = acName.trimmingCharacters(in: .whitespacesAndNewlines)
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

    static func buildLoginURL(config: PortalConfig, ip: String, acIp: String, acName: String) -> String? {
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
            ("wlan_ac_ip", acIp.trimmingCharacters(in: .whitespacesAndNewlines)),
            ("wlan_ac_name", acName.trimmingCharacters(in: .whitespacesAndNewlines)),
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

    private static func isValidIPv4(_ ip: String) -> Bool {
        let parts = ip.split(separator: ".").compactMap { Int($0) }
        return parts.count == 4 && parts.allSatisfy { $0 >= 0 && $0 <= 255 } && ip != "0.0.0.0"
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

    /// Hardware port type map from SystemConfiguration (e.g. en0 -> IEEE80211).
    private static func interfaceTypes() -> [String: String] {
        var result: [String: String] = [:]
        let list = SCNetworkInterfaceCopyAll() as NSArray
        for case let iface as SCNetworkInterface in list {
            let bsd = (SCNetworkInterfaceGetBSDName(iface) as String?) ?? ""
            let type = (SCNetworkInterfaceGetInterfaceType(iface) as String?) ?? ""
            if !bsd.isEmpty && !type.isEmpty { result[bsd] = type }
        }
        return result
    }

    private static func isWireless(_ name: String, types: [String: String]) -> Bool {
        if let type = types[name] {
            return type == (kSCNetworkInterfaceTypeIEEE80211 as String)
        }
        return name == "en0"
    }

    /// Find a physical interface IPv4 with a usable campus IP.
    /// Virtual/TUN/Clash interfaces are ignored; when a TUN takes the default
    /// route we still find the physical en* interface underneath it.
    static func localNetworkInfo() -> LocalNetworkInfo {
        let types = interfaceTypes()
        let virtualPrefixes = ["utun", "ipsec", "ppp", "awdl", "llw", "bridge", "ap", "gif", "stf", "lo"]
        var primaryName = ""
        if let store = SCDynamicStoreCreate(nil, "CQJTUWatchdog" as CFString, nil, nil),
           let global = SCDynamicStoreCopyValue(store, "State:/Network/Global/IPv4" as CFString) as? [String: Any],
           let name = global["PrimaryInterface"] as? String {
            primaryName = name
        }

        var entries: [(name: String, ip: String, order: Int)] = []
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0 else { return LocalNetworkInfo() }
        defer { freeifaddrs(ifaddr) }
        var ptr = ifaddr
        while let p = ptr {
            defer { ptr = p.pointee.ifa_next }
            let flags = Int32(p.pointee.ifa_flags)
            guard (flags & IFF_UP) != 0, (flags & IFF_LOOPBACK) == 0 else { continue }
            guard let addr = p.pointee.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET) else { continue }
            let name = String(cString: p.pointee.ifa_name)
            guard !virtualPrefixes.contains(where: { name.hasPrefix($0) }) else { continue }
            guard name.hasPrefix("en") || name.hasPrefix("eth") else { continue }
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
            let order = name == primaryName ? 0 : (isWireless(name, types: types) ? 1 : 2)
            entries.append((name: name, ip: ip, order: order))
        }
        guard let best = entries.sorted(by: { $0.order < $1.order }).first else {
            return LocalNetworkInfo()
        }
        return LocalNetworkInfo(ip: best.ip, interfaceName: best.name, wireless: isWireless(best.name, types: types))
    }

    /// Backward-compatible helper for UI/tests.
    static func localWifiIP() -> String {
        localNetworkInfo().ip
    }

    // MARK: - HTTP helpers

    private final class NoRedirectDelegate: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    /// No-redirect fetch that bypasses system proxy. Returns (status, Location, body).
    static func fetchNoRedirect(_ url: URL, timeout: TimeInterval = 5) async -> (Int, String, String) {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = timeout
        cfg.timeoutIntervalForResource = timeout + 2
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        cfg.httpShouldSetCookies = false
        cfg.connectionProxyDictionary = [:]
        cfg.waitsForConnectivity = false
        let delegate = NoRedirectDelegate()
        let session = URLSession(configuration: cfg, delegate: delegate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let req = makeRequest(url, timeout: timeout)
        do {
            let (data, resp) = try await session.data(for: req)
            let http = resp as? HTTPURLResponse
            let location = http?.value(forHTTPHeaderField: "Location") ?? ""
            let body = String(data: data, encoding: .utf8) ?? ""
            return (http?.statusCode ?? 0, location, body)
        } catch {
            return (0, "", "")
        }
    }

    static func probePortalContext() async -> PortalProbe {
        let p204 = await fetchNoRedirect(probe204URL, timeout: 3)
        let c1 = extractPortalContext(location: p204.1, body: p204.2)
        let root = await fetchNoRedirect(portalURL, timeout: 3)
        let c2 = extractPortalContext(location: root.1, body: root.2)
        var ctx = PortalContext()
        mergeContext(&ctx, c1, prefix: "probe")
        mergeContext(&ctx, c2, prefix: "portal")
        return PortalProbe(context: ctx, probeStatus: p204.0, portalStatus: root.0)
    }

    /// Cheap online probe: generate_204 returns 204 with an empty body when
    /// authorized; when Dr.COM kicks the session it redirects to the portal.
    static func probeOnlineLight(timeout: TimeInterval = 2.0) async -> LightProbe {
        let req = makeRequest(probe204URL, timeout: timeout)
        do {
            let (data, resp) = try await lightSession.data(for: req)
            let http = resp as? HTTPURLResponse
            let status = http?.statusCode ?? 0
            var probe = LightProbe()
            probe.online = status == 204
            if !probe.online {
                let location = http?.value(forHTTPHeaderField: "Location") ?? ""
                let body = String(data: data.prefix(512), encoding: .utf8) ?? ""
                let text = (location + "\n" + body).lowercased()
                probe.portal = portalMarkers.contains { text.contains($0) }
            }
            return probe
        } catch {
            return LightProbe()
        }
    }

    /// Baidu fallback; only consulted when the 204 probe is ambiguous.
    static func checkBaiduOnline(timeout: TimeInterval = 4.0) async -> Bool {
        let req = makeRequest(baiduURL, timeout: timeout)
        do {
            let (data, resp) = try await session.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return false }
            let text = String(data: data, encoding: .utf8)?.lowercased() ?? ""
            return text.contains("baidu")
        } catch {
            return false
        }
    }

    /// Resilient online check: 204 -> confirm retry after 0.6s -> rare Baidu
    /// fallback only when two probes failed for non-portal reasons.
    static func checkOnline() async -> Bool {
        let first = await probeOnlineLight()
        if first.online { return true }
        try? await Task.sleep(nanoseconds: onlineConfirmDelay)
        let second = await probeOnlineLight()
        if second.online { return true }
        if first.portal && second.portal { return false }
        return await checkBaiduOnline()
    }

    /// Post-login verification: poll generate_204; Baidu only as a final fallback.
    static func verifyOnlineAfterLogin(timeout: TimeInterval = 4.5) async -> Bool {
        let deadline = Date().addingTimeInterval(max(0.6, timeout))
        var hadNonPortalFailure = false
        while true {
            if Task.isCancelled { return false }
            let remaining = max(0.5, deadline.timeIntervalSinceNow)
            let probe = await probeOnlineLight(timeout: min(2.0, remaining))
            if probe.online { return true }
            if !probe.portal { hadNonPortalFailure = true }
            let left = deadline.timeIntervalSinceNow
            if left <= 0.05 { break }
            try? await Task.sleep(nanoseconds: UInt64(min(0.55, left) * 1_000_000_000))
        }
        if hadNonPortalFailure && timeout >= 3.0 {
            return await checkBaiduOnline(timeout: 3.0)
        }
        return false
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

    // MARK: - chkstatus

    static func parseChkstatus(_ body: String) -> ChkStatus {
        var out = ChkStatus()
        guard let start = body.firstIndex(of: "{"), let end = body.lastIndex(of: "}"), start < end else { return out }
        let jsonText = String(body[start...end])
        guard let data = jsonText.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return out }
        out.parsed = true
        if let r = obj["result"] as? NSNumber { out.result = r.intValue }
        out.account = (obj["uid"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        var ip = (obj["v4ip"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if ip.isEmpty || ip == "0.0.0.0" {
            ip = (obj["v46ip"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if !isValidIPv4(ip) { ip = "" }
        out.ip = ip
        out.online = out.result == 1 && (!out.account.isEmpty || !out.ip.isEmpty)
        return out
    }

    static func queryChkstatus() async -> ChkStatus {
        let urlString = "http://\(portalHost)/drcom/chkstatus?callback=dr1001&v=\(Int.random(in: 1000...9999))&lang=zh"
        guard let url = URL(string: urlString) else { return ChkStatus() }
        let res = await fetchNoRedirect(url, timeout: 4)
        if res.0 != 200 || res.2.isEmpty { return ChkStatus() }
        return parseChkstatus(res.2)
    }

    // MARK: - Login

    private static func parseResultCode(_ body: String) -> Int {
        guard let start = body.firstIndex(of: "{"), let end = body.lastIndex(of: "}"), start < end,
              let data = String(body[start...end]).data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let r = obj["result"] as? NSNumber else { return -1 }
        return r.intValue
    }

    private static func isConflict(_ body: String) -> Bool {
        let text = body.lowercased()
        let markers = ["已在线", "已经在线", "在线中", "会话冲突", "重复登录",
                       "already online", "session conflict", "multiple login",
                       "account online", "max online"]
        return markers.contains { text.contains($0) }
    }

    static func login(config: PortalConfig, ip: String, acIp: String, acName: String) async -> PortalResponse {
        guard let urlString = buildLoginURL(config: config, ip: ip, acIp: acIp, acName: acName),
              let url = URL(string: urlString) else { return PortalResponse() }
        let referer = manualPageURL(ip: ip, acIp: acIp, acName: acName)
        let req = makeRequest(url, referer: referer, timeout: 10)
        do {
            let (data, resp) = try await session.data(for: req)
            let body = String(data: data, encoding: .utf8) ?? ""
            return PortalResponse(statusCode: (resp as? HTTPURLResponse)?.statusCode ?? 0,
                                  body: body, conflict: isConflict(body))
        } catch {
            return PortalResponse()
        }
    }

    /// Dynamic AC login flow: probe context -> chkstatus -> conditional logout
    /// only for fake-online / conflict -> try AC candidates -> verify 204.
    static func recover(config: PortalConfig) async -> Bool {
        guard !Task.isCancelled else { return false }
        let info = localNetworkInfo()
        let ip = info.ip
        guard !ip.isEmpty else { return false }

        let chk = await queryChkstatus()
        var probe = await probePortalContext()
        var loggedOut = false
        let fakeOnline = chk.parsed && chk.online
        if fakeOnline {
            print("portal reports ONLINE but internet unreachable -> fake session; logout first")
            _ = await logout(ip: ip)
            loggedOut = true
            try? await Task.sleep(nanoseconds: 400_000_000)
            probe = await probePortalContext()
        } else {
            print("portal reports OFFLINE/unknown -> direct login without logout")
        }

        let candidates = buildAcCandidates(config: config, context: probe.context, wireless: info.wireless)
        let deadline = Date().addingTimeInterval(25)
        print("network=\(info.interfaceName) wired=\(!info.wireless) candidates source=\(probe.context.source.isEmpty ? "-" : probe.context.source)")
        for (acIp, acName, source) in candidates {
            if Task.isCancelled { return false }
            if Date() >= deadline { break }
            print("trying AC candidate source=\(source) ac_ip=\(acIp.isEmpty ? "(empty)" : acIp)")
            var resp = await login(config: config, ip: ip, acIp: acIp, acName: acName)
            if resp.conflict && !loggedOut {
                print("session conflict detected -> logout once then retry same candidate")
                _ = await logout(ip: ip)
                loggedOut = true
                try? await Task.sleep(nanoseconds: 400_000_000)
                resp = await login(config: config, ip: ip, acIp: acIp, acName: acName)
            }
            let wait = parseResultCode(resp.body) == 1 ? 4.5 : 1.0
            let verifyFor = min(wait, max(0.5, deadline.timeIntervalSinceNow))
            if await verifyOnlineAfterLogin(timeout: verifyFor) { return true }
        }
        if Task.isCancelled { return false }
        return await checkOnline()
    }

    static func redact(_ url: String) -> String {
        var s = url
        let patterns: [(String, String)] = [
            ("(user_password|password|upass)=([^&]*)", "$1=***"),
            ("(user_account)=([^&]*)", "$1=***")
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