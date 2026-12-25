# Swift GUI source fixtures

This directory contains minimal programmatic GUI entrypoints for iOS, tvOS, and macOS. `Package.swift` records three dependency-free SwiftPM executable targets for later project-ingestion experiments.

The current Linux probe runner compiles and links these files directly with `swiftc`, one target at a time. It does not invoke SwiftPM, package an `.app`, execute a binary, or test signing. The UIKit/AppKit calls are compile-time source canaries only.
