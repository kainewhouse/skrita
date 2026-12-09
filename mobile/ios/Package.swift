// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "SkritaCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "SkritaCore", targets: ["SkritaCore"])],
    targets: [
        .target(name: "SkritaCore", resources: [.process("Resources")]),
        .testTarget(name: "SkritaCoreTests", dependencies: ["SkritaCore"], resources: [.process("Resources")])
    ],
    swiftLanguageModes: [.v5]
)
