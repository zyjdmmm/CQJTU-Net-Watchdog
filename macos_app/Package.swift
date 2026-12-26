// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "CQJTUWatchdog",
    platforms: [
        .macOS(.v13)
    ],
    products: [
        .executable(name: "CQJTUWatchdog", targets: ["CQJTUWatchdog"])
    ],
    targets: [
        .executableTarget(
            name: "CQJTUWatchdog",
            path: "Sources/CQJTUWatchdog"
        ),
        .testTarget(
            name: "CQJTUWatchdogTests",
            dependencies: ["CQJTUWatchdog"],
            path: "Tests/CQJTUWatchdogTests"
        )
    ],
    swiftLanguageVersions: [.v5]
)