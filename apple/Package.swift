// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "HomeBuddy",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.library(name: "HomeBuddyCore", targets: ["HomeBuddyCore"]),
               .executable(name: "HomeBuddy", targets: ["HomeBuddyApp"]),
               .executable(name: "HomeBuddyChecks", targets: ["HomeBuddyChecks"])],
    targets: [
        .target(name: "HomeBuddyCore"),
        .executableTarget(name: "HomeBuddyApp", dependencies: ["HomeBuddyCore"]),
        // A portable check runner also works with Apple's command-line tools,
        // which don't ship XCTest. It runs the real async core against a fake transport.
        .executableTarget(name: "HomeBuddyChecks", dependencies: ["HomeBuddyCore"], path: "Tests/HomeBuddyCoreTests"),
    ]
)
