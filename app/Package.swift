// swift-tools-version: 6.0
// Builds the Mac app with Apple's Command Line Tools (no Xcode needed): see build_mac_app.sh.
// The iPhone build still goes through Xcode via project.yml.
import PackageDescription

let package = Package(
    name: "Closer",
    platforms: [.macOS("26.0"), .iOS("26.0")],
    targets: [
        .executableTarget(
            name: "Closer",
            path: "Closer",
            exclude: ["Resources"]   // sample feed is copied into the .app by build_mac_app.sh
        )
    ]
)
