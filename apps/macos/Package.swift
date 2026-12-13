// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "AITeleprompter",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "AITeleprompter", targets: ["AITeleprompter"]),
        .executable(name: "sck-spike", targets: ["SCKSpike"]),
        .executable(name: "mic-spike", targets: ["MicSpike"]),
        .executable(name: "ipc-spike", targets: ["IPCSpike"]),
    ],
    targets: [
        .target(
            name: "TeleprompterCore",
            path: "Sources/Core",
            linkerSettings: [
                .linkedFramework("ScreenCaptureKit"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("CoreMedia"),
            ]
        ),
        .executableTarget(
            name: "AITeleprompter",
            dependencies: ["TeleprompterCore"],
            path: "Sources/App",
            linkerSettings: [.linkedFramework("Carbon")]
        ),
        .executableTarget(name: "SCKSpike", dependencies: ["TeleprompterCore"], path: "Sources/Spikes/SCKSpike"),
        .executableTarget(name: "MicSpike", dependencies: ["TeleprompterCore"], path: "Sources/Spikes/MicSpike"),
        .executableTarget(name: "IPCSpike", dependencies: ["TeleprompterCore"], path: "Sources/Spikes/IPCSpike"),
        .testTarget(
            name: "TeleprompterCoreTests",
            dependencies: ["TeleprompterCore"],
            path: "Tests/TeleprompterCoreTests"
        ),
    ],
    swiftLanguageModes: [.v5]
)
