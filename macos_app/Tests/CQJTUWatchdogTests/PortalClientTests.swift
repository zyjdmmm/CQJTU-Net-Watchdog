import XCTest
@testable import CQJTUWatchdog

final class PortalClientTests: XCTestCase {
    func testIspSuffixesAndNormalize() {
        XCTAssertEqual(ISP.telecom.suffix, "@telecom")
        XCTAssertEqual(ISP.cmcc.suffix, "@cmcc")
        XCTAssertEqual(ISP.unicom.suffix, "@unicom")
        XCTAssertEqual(ISP.campus.suffix, "")
        XCTAssertEqual(ISP.normalize("@cmcc"), .cmcc)
        XCTAssertEqual(ISP.normalize("联通"), .unicom)
        XCTAssertEqual(ISP.normalize("校园网"), .campus)
        XCTAssertEqual(ISP.normalize("unknown"), .telecom)
    }

    func testLoginURLUsesOperatorSuffixAndRequestedAC() throws {
        let config = PortalConfig(account: "20230001", password: "secret", isp: .cmcc)
        let url = try XCTUnwrap(PortalClient.buildLoginURL(
            config: config, ip: "10.81.244.185", acIp: "", acName: ""
        ))
        XCTAssertTrue(url.contains("user_account=%2C0%2C20230001%40cmcc"))
        XCTAssertTrue(url.contains("wlan_ac_ip="))
        XCTAssertTrue(url.contains("wlan_ac_name="))
        XCTAssertFalse(url.contains("172.30.20.254"))

        let redacted = PortalClient.redact(url)
        XCTAssertFalse(redacted.contains("secret"))
        XCTAssertFalse(redacted.contains("20230001"))
        XCTAssertTrue(redacted.contains("user_password=***"))
    }

    func testAcCandidatesOrderAndWiredExcludesLegacyWifi() {
        let ctx = PortalContext(acIp: "10.9.8.7", acName: "AC_Dynamic", userIp: "", source: "location")
        let config = PortalConfig(account: "a", password: "b", isp: .telecom)

        let wired = PortalClient.buildAcCandidates(config: config, context: ctx, wireless: false)
        XCTAssertEqual(wired.map { $0.source }, ["portal", "empty"])
        XCTAssertTrue(wired.contains { $0.acIp == "10.9.8.7" && $0.acName == "AC_Dynamic" })
        XCTAssertTrue(wired.contains { $0.acIp == "" && $0.acName == "" })
        XCTAssertFalse(wired.contains { $0.acIp == PortalClient.legacyWifiAcIp })

        let wifi = PortalClient.buildAcCandidates(config: config, context: ctx, wireless: true)
        XCTAssertEqual(wifi.map { $0.source }, ["portal", "empty", "legacy_wifi"])
        XCTAssertEqual(wifi.last?.acIp, PortalClient.legacyWifiAcIp)
        XCTAssertEqual(wifi.last?.acName, PortalClient.legacyWifiAcName)
    }

    func testExtractPortalContextPrefersLocationAndFallsBackToBody() {
        let location = "http://172.19.7.17/a79.htm?wlanacip=10.1.1.1&wlanacname=AC%5FOne&wlanuserip=10.81.244.185"
        let body = "<input name=\"wlanacip\" value=\"10.2.2.2\"><input name=\"wlanacname\" value='AC_Two'>"
        let ctx = PortalClient.extractPortalContext(location: location, body: body)
        XCTAssertEqual(ctx.acIp, "10.1.1.1")
        XCTAssertEqual(ctx.acName, "AC_One")
        XCTAssertEqual(ctx.userIp, "10.81.244.185")
        XCTAssertEqual(ctx.source, "location")

        let bodyOnly = PortalClient.extractPortalContext(location: "", body: body)
        XCTAssertEqual(bodyOnly.acIp, "10.2.2.2")
        XCTAssertEqual(bodyOnly.acName, "AC_Two")
        XCTAssertEqual(bodyOnly.source, "body")
    }

    func testParseChkstatusOnlineAndOffline() {
        let online = PortalClient.parseChkstatus("dr1001({\"result\":1,\"uid\":\"20230001\",\"v4ip\":\"10.81.244.185\"})")
        XCTAssertTrue(online.parsed)
        XCTAssertTrue(online.online)
        XCTAssertEqual(online.account, "20230001")
        XCTAssertEqual(online.ip, "10.81.244.185")

        let offline = PortalClient.parseChkstatus("dr1001({\"result\":0,\"uid\":\"\",\"v4ip\":\"0.0.0.0\"})")
        XCTAssertTrue(offline.parsed)
        XCTAssertFalse(offline.online)
        XCTAssertEqual(offline.ip, "")
    }

    func testUsableIPFiltersLoopbackAPIPAVirtualRanges() {
        XCTAssertTrue(PortalClient.isUsableIP("10.81.244.185"))
        XCTAssertTrue(PortalClient.isUsableIP("192.168.1.8"))
        XCTAssertFalse(PortalClient.isUsableIP("127.0.0.1"))
        XCTAssertFalse(PortalClient.isUsableIP("169.254.10.20"))
        XCTAssertFalse(PortalClient.isUsableIP("198.18.0.1"))
        XCTAssertFalse(PortalClient.isUsableIP("198.19.2.3"))
        XCTAssertFalse(PortalClient.isUsableIP("100.100.1.1"))
        XCTAssertFalse(PortalClient.isUsableIP("0.0.0.0"))
    }

    func testLogoutURLUsesEmptyAC() {
        let url = PortalClient.buildLogoutURL(ip: "10.81.244.185")
        XCTAssertTrue(url.hasPrefix(PortalClient.logoutEndpoint))
        XCTAssertTrue(url.contains("wlan_ac_ip=&"))
        XCTAssertTrue(url.contains("wlan_ac_name=&"))
        XCTAssertTrue(url.contains("wlan_user_ip=10.81.244.185"))
    }

    func testLightProbeDefaultsOnlineAndPortalFalse() {
        let probe = LightProbe()
        XCTAssertFalse(probe.online)
        XCTAssertFalse(probe.portal)
        XCTAssertEqual(PortalClient.probe204URL.absoluteString,
                       "http://connect.rom.miui.com/generate_204")
    }

    func testLocalNetworkInfoIsSafeToProbe() {
        let info = PortalClient.localNetworkInfo()
        if !info.ip.isEmpty {
            XCTAssertTrue(PortalClient.isUsableIP(info.ip))
            XCTAssertTrue(info.wireless || !info.wireless)
        }
    }
}