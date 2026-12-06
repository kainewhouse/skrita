// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "NotStravaCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "NotStravaCore", targets: ["NotStravaCore"])],
    targets: [
        .target(name: "NotStravaCore", resources: [.process("Resources")]),
        .testTarget(name: "NotStravaCoreTests", dependencies: ["NotStravaCore"])
    ],
    swiftLanguageModes: [.v5]
)
