# Existing iNIX build pipeline and macOS boundary

**Audit date: 16 October 2026.** This is a source review of the current implementation. It does not execute the VM, invoke remote services or read any configured credential values.

## Current build path

1. `inix vm-setup` bootstraps the Linux worker in [`cmd/vmSetup.go`](../../cmd/vmSetup.go#L10) and [`internal/system.go`](../../internal/system.go#L15). It installs host packages, sets KVM-related permissions, checks for amd64, memory, CPU count, free disk, KVM, nested Intel virtualisation and a desktop session, then downloads a macOS disk image and invokes `legacy-mac-vm/Customised-Boot.sh`. This is a Linux VM-host setup that depends on privileged host capabilities and a GUI, not a container-only compiler pipeline.
2. `inix build` reads `inix.json`, opens SSH/SFTP to the configured build host, and optionally archives the source tree, copies it to a per-app directory under `<mac-home>/Desktop`, and extracts it there. See [`cmd/build.go`](../../cmd/build.go#L20) and [`internal/lib.go`](../../internal/lib.go#L19). The archive/exclusion handling runs locally; subsequent build commands run remotely over SSH.
3. For `type: capacitor`, the remote flow removes the generated `ios` folder and runs `npx cap add ios` and `npx cap sync ios` ([`cmd/build.go`](../../cmd/build.go#L96)). The audited flow generates iOS only.
4. The remote build invokes [`xcode.py`](../../xcode.py#L7), which loads and edits an Xcode project file through the Python `pbxproj` package, setting iOS signing style, provisioning profile and team values. The same stage unlocks macOS keychains and runs `xcodebuild clean` followed by `xcodebuild archive` against a generic iOS destination ([`cmd/build.go`](../../cmd/build.go#L107)). These stages depend on Xcode project tooling, Apple SDK/framework inputs, macOS `security`, and `xcodebuild`.
5. The client creates export and OTA manifest plists, uploads them to the remote project directory, and asks `xcodebuild -exportArchive` to export the archive. It then invokes [`upload.py`](../../upload.py#L1) remotely to upload the IPA and manifest to object storage and returns a download URL ([`cmd/build.go`](../../cmd/build.go#L125), [`cmd/build.go`](../../cmd/build.go#L196)). `upload.py` depends on Python `boto3`, a specific server-side `~/Desktop/<app>/src/output` layout, and object-storage access. The file contains embedded credential literals; this audit intentionally omits their values. Credential remediation is outside this probe change.
6. `inix setup-project` transfers a certificate and provisioning profile, then uses macOS `security` to create/unlock a keychain, import the certificate, and install the profile ([`cmd/setupProject.go`](../../cmd/setupProject.go#L61)). `inix cleanup-server` uses `security delete-keychain` and removes the profile/project directory ([`cmd/cleanupServer.go`](../../cmd/cleanupServer.go#L15)). These are signing-state operations on the remote Mac environment.

## Replacement boundary and gaps

The current Linux component prepares a macOS VM and controls it. The product build itself is delegated to a remote macOS machine. The no-SDK Mach-O probes in this repository test only Clang/LLD output format and platform metadata; they do not replace the SDK-backed compile, `xcodebuild` graph, resource processing, bundle/archive export, signing/keychain operations, provisioning, or distribution steps above. The SDK-backed canaries add limited framework compile/link evidence, but still do not establish a complete application build.

The inspected build matrix covers the iOS path above. The audited `build` command selects only `generic/platform=iOS`, runs the iOS Capacitor commands, and emits an iOS OTA manifest. No tvOS, watchOS or visionOS build, packaging, signing or distribution flow is present in these paths. Those platforms therefore require new product-level build and delivery stages, not merely alternate target triples.

Two source-level integration defects are visible in the existing flow: `xcode.py` rejects argument lists shorter than five (`len(sys.argv) < 5`), while the invocation in `cmd/build.go` supplies three positional arguments after the script (four `sys.argv` entries total); and `cmd/build.go` does not check the returned errors from the archive export command or the two plist uploads before continuing. This audit records those boundaries without changing production behaviour.

## Source map

| Stage | Primary code paths | Host/tool dependency |
|---|---|---|
| Linux worker/VM setup | [`cmd/vmSetup.go`](../../cmd/vmSetup.go#L10), [`internal/system.go`](../../internal/system.go#L15) | amd64 Linux, apt packages, QEMU/KVM, nested virtualisation, desktop session, disk image and boot script |
| Source transfer | [`cmd/build.go`](../../cmd/build.go#L20), [`internal/lib.go`](../../internal/lib.go#L19) | local Go CLI, SSH/SFTP; remote macOS filesystem layout |
| Xcode project signing edits | [`xcode.py`](../../xcode.py#L7) | Python 3 and `pbxproj`; Xcode project data |
| Compile and archive | [`cmd/build.go`](../../cmd/build.go#L107) | remote macOS, Xcode, Apple SDKs/frameworks, `security`, `xcodebuild` |
| Export and delivery | [`cmd/build.go`](../../cmd/build.go#L125), [`upload.py`](../../upload.py#L1) | `xcodebuild -exportArchive`, Python `boto3`, object-storage credentials/configuration |
| Signing setup and cleanup | [`cmd/setupProject.go`](../../cmd/setupProject.go#L61), [`cmd/cleanupServer.go`](../../cmd/cleanupServer.go#L15) | remote macOS keychain/profile utilities and certificate/profile inputs |
