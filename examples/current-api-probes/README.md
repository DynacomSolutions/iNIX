# Current SDK API canaries

These fixtures probe a small, named set of SDK declarations. They are not a broad API compatibility test.

`macos27.m` references `NSViewCornerRadius` and two factory methods introduced with macOS 27 availability in the AppKit headers. It should compile with the macOS 27 SDK and fail to compile with macOS 26 headers. The coordinator runs those checks separately; this source does not assert a successful result by itself.
