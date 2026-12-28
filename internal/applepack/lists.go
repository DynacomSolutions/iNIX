package applepack

// RequiredSDKPlatforms must be present when packing the "sdks" component.
var RequiredSDKPlatforms = []string{
	"MacOSX",
	"iPhoneOS",
	"iPhoneSimulator",
}

// OptionalSDKPlatforms are included in the "sdks" component when installed in Xcode.
var OptionalSDKPlatforms = []string{
	"AppleTVOS",
	"AppleTVSimulator",
	"WatchOS",
	"WatchSimulator",
	"XROS",
	"XRSimulator",
}

// ToolchainLibDirs mirrors scripts/sdk/lazy_xcode.py TOOLCHAIN_LIB.
var ToolchainLibDirs = []string{
	"swift",
	"swift_static",
	"clang",
	"swift-5.0",
	"swift-5.5",
	"swift-6.2",
}

// PathSpec describes a source-to-archive rule mirrored from scripts/darwinuser/root/*.txt.
type PathSpec struct {
	Kind            string // "file" or "tree"
	Source          string // absolute path on macOS (or Xcode-relative when FromXcode is true)
	Dest            string // path relative to component root (e.g. under dxroot/ or simroot/)
	FromXcode       bool
	ExcludeSuffixes []string
}

// DxrootSystemSpecs mirrors scripts/darwinuser/root/system.txt.
var DxrootSystemSpecs = []PathSpec{
	{Kind: "file", Source: "/usr/lib/dyld", Dest: "usr/lib/dyld"},
	{Kind: "file", Source: "/System/Library/CoreServices/SystemVersion.plist", Dest: "System/Library/CoreServices/SystemVersion.plist"},
	{Kind: "file", Source: "/usr/lib/libobjc-trampolines.dylib", Dest: "usr/lib/libobjc-trampolines.dylib"},
	{Kind: "file", Source: "/usr/lib/system/libsystem_kernel.dylib", Dest: "usr/lib/system/libsystem_kernel.dylib"},
	{Kind: "file", Source: "/usr/lib/system/libsystem_platform.dylib", Dest: "usr/lib/system/libsystem_platform.dylib"},
	{Kind: "file", Source: "/usr/lib/system/libsystem_pthread.dylib", Dest: "usr/lib/system/libsystem_pthread.dylib"},
	{Kind: "tree", Source: "/bin", Dest: "bin"},
	{Kind: "tree", Source: "/System/Library/FeatureFlags", Dest: "System/Library/FeatureFlags"},
	{Kind: "tree", Source: "/System/Library/Frameworks/AppKit.framework/Versions/C/Resources", Dest: "System/Library/Frameworks/AppKit.framework/Versions/C/Resources"},
	{Kind: "tree", Source: "/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/Resources", Dest: "System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/Resources"},
	{Kind: "tree", Source: "/System/Library/PrivateFrameworks/CoreThemeDefinition.framework/Versions/A/Resources", Dest: "System/Library/PrivateFrameworks/CoreThemeDefinition.framework/Versions/A/Resources"},
	{Kind: "tree", Source: "/System/Library/PrivateFrameworks/ShareKit.framework/Versions/A/Resources", Dest: "System/Library/PrivateFrameworks/ShareKit.framework/Versions/A/Resources"},
	{Kind: "tree", Source: "/System/Library/CoreServices/SystemAppearance.bundle", Dest: "System/Library/CoreServices/SystemAppearance.bundle"},
	{Kind: "tree", Source: "/System/Library/Fonts", Dest: "System/Library/Fonts"},
	{Kind: "tree", Source: "/System/Library/Sounds", Dest: "System/Library/Sounds"},
	{Kind: "tree", Source: "/System/Library/Keyboard Layouts", Dest: "System/Library/Keyboard Layouts"},
	{Kind: "tree", Source: "/System/Library/CoreServices/CoreGlyphs.bundle", Dest: "System/Library/CoreServices/CoreGlyphs.bundle"},
	{Kind: "tree", Source: "/System/Library/CoreServices/CoreGlyphsPrivate.bundle", Dest: "System/Library/CoreServices/CoreGlyphsPrivate.bundle"},
	{Kind: "tree", Source: "/System/Library/CoreServices/CoreTypes.bundle", Dest: "System/Library/CoreServices/CoreTypes.bundle"},
	{Kind: "tree", Source: "/System/Library/CoreServices/IconsetResources.bundle", Dest: "System/Library/CoreServices/IconsetResources.bundle"},
	{Kind: "tree", Source: "/System/Library/CoreServices/CommonCocoaPanels.bundle", Dest: "System/Library/CoreServices/CommonCocoaPanels.bundle"},
	{Kind: "tree", Source: "/System/Library/PrivateFrameworks/SFSymbols.framework", Dest: "System/Library/PrivateFrameworks/SFSymbols.framework"},
	{Kind: "tree", Source: "/usr/share/icu", Dest: "usr/share/icu"},
	{Kind: "tree", Source: "/System/Library/Frameworks/Foundation.framework", Dest: "System/Library/Frameworks/Foundation.framework"},
	{Kind: "tree", Source: "/System/Library/Frameworks/CoreFoundation.framework", Dest: "System/Library/Frameworks/CoreFoundation.framework"},
	{Kind: "tree", Source: "/System/Library/Frameworks/CoreData.framework", Dest: "System/Library/Frameworks/CoreData.framework"},
	{Kind: "tree", Source: "/System/Library/Frameworks/CoreServices.framework", Dest: "System/Library/Frameworks/CoreServices.framework"},
	{Kind: "tree", Source: "/System/Library/Frameworks/Security.framework", Dest: "System/Library/Frameworks/Security.framework"},
	{Kind: "file", Source: "/usr/share/firmlinks", Dest: "usr/share/firmlinks"},
	{Kind: "file", Source: "/usr/libexec/lsd", Dest: "usr/libexec/lsd"},
	{Kind: "file", Source: "/usr/libexec/secinitd", Dest: "usr/libexec/secinitd"},
	{Kind: "file", Source: "/usr/libexec/containermanagerd", Dest: "usr/libexec/containermanagerd"},
	{Kind: "file", Source: "/usr/libexec/containermanagerd_system", Dest: "usr/libexec/containermanagerd_system"},
	{Kind: "tree", Source: "/System/Library/PrivateFrameworks/ContainerManagerCommon.framework/Versions/A/Resources", Dest: "System/Library/PrivateFrameworks/ContainerManagerCommon.framework/Versions/A/Resources"},
	{Kind: "tree", Source: "/System/Library/Sandbox/Profiles", Dest: "System/Library/Sandbox/Profiles"},
	{Kind: "file", Source: "/usr/libexec/dirhelper", Dest: "usr/libexec/dirhelper"},
	{Kind: "file", Source: "/System/Library/CoreServices/coreservicesd", Dest: "System/Library/CoreServices/coreservicesd"},
	{Kind: "file", Source: "/System/Library/CoreServices/launchservicesd", Dest: "System/Library/CoreServices/launchservicesd"},
	{Kind: "file", Source: "/System/Library/LaunchAgents/com.apple.secinitd.plist", Dest: "System/Library/LaunchAgents/com.apple.secinitd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchAgents/com.apple.containermanagerd.plist", Dest: "System/Library/LaunchAgents/com.apple.containermanagerd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchAgents/com.apple.lsd.plist", Dest: "System/Library/LaunchAgents/com.apple.lsd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.containermanagerd.system.plist", Dest: "System/Library/LaunchDaemons/com.apple.containermanagerd.system.plist"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.coreservicesd.plist", Dest: "System/Library/LaunchDaemons/com.apple.coreservicesd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.coreservices.launchservicesd.plist", Dest: "System/Library/LaunchDaemons/com.apple.coreservices.launchservicesd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist", Dest: "System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist"},
	{Kind: "file", Source: "/usr/libexec/trustd", Dest: "usr/libexec/trustd"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.trustd.plist", Dest: "System/Library/LaunchDaemons/com.apple.trustd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchAgents/com.apple.trustd.agent.plist", Dest: "System/Library/LaunchAgents/com.apple.trustd.agent.plist"},
	{Kind: "file", Source: "/usr/sbin/securityd", Dest: "usr/sbin/securityd"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.securityd.plist", Dest: "System/Library/LaunchDaemons/com.apple.securityd.plist"},
	{Kind: "file", Source: "/usr/bin/security", Dest: "usr/bin/security"},
	{Kind: "file", Source: "/usr/bin/sw_vers", Dest: "usr/bin/sw_vers"},
	{Kind: "file", Source: "/usr/libexec/diskarbitrationd", Dest: "usr/libexec/diskarbitrationd"},
	{Kind: "file", Source: "/usr/libexec/configd", Dest: "usr/libexec/configd"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.diskarbitrationd.plist", Dest: "System/Library/LaunchDaemons/com.apple.diskarbitrationd.plist"},
	{Kind: "file", Source: "/System/Library/LaunchDaemons/com.apple.configd.plist", Dest: "System/Library/LaunchDaemons/com.apple.configd.plist"},
	{Kind: "tree", Source: "/usr/share/terminfo", Dest: "usr/share/terminfo"},
	{Kind: "file", Source: "/usr/bin/arch", Dest: "usr/bin/arch"},
	{Kind: "file", Source: "/bin/zsh", Dest: "bin/zsh"},
	{Kind: "file", Source: "/bin/bash", Dest: "bin/bash"},
	{Kind: "file", Source: "/bin/sh", Dest: "bin/sh"},
	{Kind: "file", Source: "/usr/bin/ditto", Dest: "usr/bin/ditto"},
}

// DxrootConsumerDataSpecs mirrors scripts/darwinuser/root/consumer-data.txt.
// Entries with FromXcode=true resolve Source relative to the detected Xcode.app
// and place them under dxroot/Applications/<XcodeAppName>/<Dest>.
var DxrootConsumerDataSpecs = append([]PathSpec{
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/MacOSX.platform/Developer/Library/Frameworks",
		Dest:            "Contents/Developer/Platforms/MacOSX.platform/Developer/Library/Frameworks",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM", ".swiftmodule", ".swiftinterface", ".swiftdoc"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/MacOSX.platform/Developer/Library/PrivateFrameworks",
		Dest:            "Contents/Developer/Platforms/MacOSX.platform/Developer/Library/PrivateFrameworks",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:      "file",
		Source:    "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/libXCTestBundleInject.dylib",
		Dest:      "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/libXCTestBundleInject.dylib",
		FromXcode: true,
	},
	{
		Kind:      "file",
		Source:    "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/libXCTestSwiftSupport.dylib",
		Dest:      "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/libXCTestSwiftSupport.dylib",
		FromXcode: true,
	},
	{
		Kind:      "file",
		Source:    "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/lib_TestingInterop.dylib",
		Dest:      "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/lib_TestingInterop.dylib",
		FromXcode: true,
	},
	{
		Kind:      "tree",
		Source:    "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/XCTest.swiftmodule",
		Dest:      "Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/XCTest.swiftmodule",
		FromXcode: true,
	},
	{
		Kind:      "file",
		Source:    "Contents/Developer/usr/bin/xctest",
		Dest:      "Contents/Developer/usr/bin/xctest",
		FromXcode: true,
	},
	{
		Kind:            "tree",
		Source:          "/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms/iphoneos/Library/Frameworks",
		Dest:            "Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms/iphoneos/Library/Frameworks",
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms/iphoneos/Library/PrivateFrameworks",
		Dest:            "Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms/iphoneos/Library/PrivateFrameworks",
		ExcludeSuffixes: []string{".dSYM"},
	},
}, swiftTestingModules()...)

// The general runtime rule skips compiler modules. Restore the Swift Testing
// interfaces and cross-import overlays which the project compiler needs.
func swiftTestingModules() []PathSpec {
	var specs []PathSpec
	for _, name := range []string{"Testing", "_Testing_AppKit", "_Testing_CoreGraphics", "_Testing_CoreImage", "_Testing_CoreTransferable", "_Testing_Foundation"} {
		dir := "Contents/Developer/Platforms/MacOSX.platform/Developer/Library/Frameworks/" + name + ".framework/Versions/A/Modules"
		specs = append(specs, PathSpec{Kind: "tree", Source: dir, Dest: dir, FromXcode: true})
	}
	return specs
}

// DxrootCryptexPaths mirrors scripts/darwinuser/root/cryptex.txt.
var DxrootCryptexPaths = []string{
	"/System/Library/Frameworks/WebKit.framework",
}

// SimDeveloperSpecs mirrors scripts/darwinuser/root/sim-developer.txt.
var SimDeveloperSpecs = []PathSpec{
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/Frameworks",
		Dest:            "Developer/Library/Frameworks",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks/XCTestCore.framework",
		Dest:            "Developer/Library/PrivateFrameworks/XCTestCore.framework",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks/XCTestSupport.framework",
		Dest:            "Developer/Library/PrivateFrameworks/XCTestSupport.framework",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks/XCUnit.framework",
		Dest:            "Developer/Library/PrivateFrameworks/XCUnit.framework",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks/XCTAutomationSupport.framework",
		Dest:            "Developer/Library/PrivateFrameworks/XCTAutomationSupport.framework",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks/ResultDataPublisher.framework",
		Dest:            "Developer/Library/PrivateFrameworks/ResultDataPublisher.framework",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
	{
		Kind:      "tree",
		Source:    "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/usr/lib",
		Dest:      "Developer/usr/lib",
		FromXcode: true,
	},
	{
		Kind:            "tree",
		Source:          "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Agents",
		Dest:            "Developer/Library/Xcode/Agents",
		FromXcode:       true,
		ExcludeSuffixes: []string{".dSYM"},
	},
}
