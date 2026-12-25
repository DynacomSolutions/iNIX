# INIX-001: audit of existing iNIX build paths and assumptions

- Board row: 1.INIX-001 (`TASKS.md`)
- Audited revision: `main` at `504609b` (`docs: add Apple pipeline investigation task board (#7)`)
- Method: static reading of every tracked source file. Nothing was built or run, so every statement below is source inspection, not proof of a working build.
- Scope listed in the task included `scripts/`. No `scripts/` directory exists at this revision. The only non-Go helpers are `xcode.py` and `upload.py`. Tracked files: `main.go`, `cmd/*.go` (7), `internal/*.go` (5), `xcode.py`, `upload.py`, `inix.json`, `go.mod`, `.github/workflows/release.yml`, `.github/CODEOWNERS`, `README.md` (one line), `.gitignore`, `LICENSE`, `TASKS.md`. There are no tests.
- Credential policy: no credential value is reproduced here. See "Security findings".

## 1. Summary

iNIX is a Go (Cobra) CLI with two roles:

1. A **Linux worker bootstrap** (`vm-setup`, `install-dependencies`, `boot-vm`) that installs QEMU/KVM tooling, clones an legacy-mac-vm fork and boots a macOS virtual machine from a pre-built disk image.
2. A **client** (`setup-project`, `build`, `cleanup-server`) that SSHes into a macOS host (the VM, or any Mac) and runs `xcodebuild`, `security`, `npx cap` and two Python helpers there.

Every build, signing, export and upload step runs on macOS, over SSH, on the remote side. Nothing compiles on Linux. The "Linux" part of iNIX only hosts a macOS guest. This is the opposite of the board requirement (all compilation, resource generation, packaging and signing on x86-64 Linux with no macOS stage). The existing path is therefore a baseline to be replaced, not a candidate to extend.

Only iOS (device, ad-hoc distribution) is implemented. No other Apple platform has any code, flag or configuration.

## 2. Command surface

| Command | File:line | Runs where | Purpose |
|---|---|---|---|
| `inix init` | `cmd/init.go:12` | local | Writes a template `inix.json` (`internal/config.go:82`) |
| `inix vm-setup` | `cmd/vmSetup.go:11` | Linux worker | Install packages, clone legacy-mac-vm, fetch images, boot VM |
| `inix install-dependencies` | `cmd/dependencies.go:11` | Linux worker | Body identical to `vm-setup` (duplicate) |
| `inix boot-vm` | `cmd/bootVm.go:12` | Linux worker | Run `legacy-mac-vm/Customised-Boot.sh` |
| `inix setup-project` | `cmd/setupProject.go:15` | client, then remote macOS | Upload certificate and profile, create keychain, import |
| `inix build` | `cmd/build.go:15` | client, then remote macOS | Upload source, Capacitor, sign, archive, export, publish |
| `inix cleanup-server` | `cmd/cleanupServer.go:12` | client, then remote macOS | Delete keychain, profile and project folder |

## 3. Dependency map

"Apple/macOS" means the stage needs macOS, Apple hardware (or a macOS guest) or an Apple-only tool at the point it runs. "Host" is where the command executes.

### 3.1 Stage table (execution order of `inix vm-setup` then `inix build`)

| # | Stage | File:line | Inputs | Outputs | Host | Needs Apple/macOS? |
|---|---|---|---|---|---|---|
| 1 | Local system setup: apt install | `internal/system.go:16`, `internal/dependencies.go:58` | package list: `cpu-checker qemu uml-utilities virt-manager git wget libguestfs-tools p7zip-full make dmg2img`; `sudo` | installed packages | Linux (Debian/Ubuntu only; `apt-get`) | No |
| 2 | Group permissions | `internal/dependencies.go:92` | `sudo usermod` for `kvm`, `libvirt`, `input` | group membership | Linux | No |
| 3 | Clone legacy-mac-vm fork | `internal/dependencies.go:24` (clone at `:44`) | third-party GitHub fork URL (unpinned, `Depth: 1`, default branch) | `./legacy-mac-vm/` | Linux, network | No (but fork content is outside this repo) |
| 4 | Host spec gate | `internal/system.go:32` | `runtime.GOARCH == amd64`; RAM >= 16 GiB (`:47`); >= 4 logical CPUs (`:59`); > 128 GiB free on `/` (`:71`); `kvm-ok` (`:127`); `/sys/module/kvm_intel/parameters/nested == Y` (`:139`, Intel only, AMD `kvm_amd` unsupported); desktop env var set (`:94`); apt, dnf or pacman present (`:149`) | pass/fail. On failure the callers print and continue (`cmd/vmSetup.go:22-26`) | x86-64 Linux with Intel VT-x | No |
| 5 | Mac image download | `internal/dependencies.go:110` | URL typed at an interactive prompt (`:114`); files `mac_hdd_ng2.img`, `BaseSystem.img` | `legacy-mac-vm/mac_hdd_ng2.img`, `legacy-mac-vm/BaseSystem.img` | Linux | Yes: the images are pre-built macOS system and disk images, obtained from a private bucket, not built here. Provenance, version and licence are not recorded anywhere in the repo |
| 6 | Boot macOS VM | `internal/system.go:117`, `cmd/bootVm.go:18` | `bash -c "cd legacy-mac-vm && ./Customised-Boot.sh"`; script lives only in the cloned fork | running macOS guest (QEMU/KVM, x86-64) | Linux with KVM | Yes: runs a macOS guest. `Customised-Boot.sh` is blocking and output is returned only on exit; `boot-vm` discards the formatted error (`cmd/bootVm.go:21`, `fmt.Errorf` result unused) |
| 7 | SSH connect | `internal/lib.go:91` | `host` and `ssh_key` from `inix.json` (`internal/config.go:26-27`, default `~/.ssh/id_rsa` at `:75-77`); user hard-coded (`cmd/build.go:37`); port 22 (`lib.go:113`); passphrase prompt (`:76`) | `*ssh.Client` | client -> remote | Remote must be macOS (see stages 9 onward). Host key not verified (`lib.go:110`, `InsecureIgnoreHostKey`) |
| 8 | SFTP / tar upload of source | `cmd/build.go:74-93`, `internal/lib.go:19,130` | `--src-dir` or cwd; excludes (`lib.go:213`); remote dir under a hard-coded macOS home path (`build.go:49`) | `/Users/<user>/Desktop/<app_id>/src/output.tar`, then `tar -xvf` remotely (`build.go:93`) | client; extract on remote | Remote path is macOS-layout (`/Users`). Archive is regular tar, so the client side is portable |
| 9 | Signing setup (`setup-project`, run once before build) | `cmd/setupProject.go:73-106` | `.cer` and `.mobileprovision` paths (flags `:123-124`); fixed keychain password (see findings) | remote `<app_id>.keychain-db`; certificate imported; profile copied to `~/Library/MobileDevice/Provisioning Profiles/` | remote macOS | Yes: `security create-keychain`, `list-keychains`, `unlock-keychain`, `import`, `/usr/bin/codesign` trust. Imports a `.cer` only, so the private key must already exist on the Mac; the CLI never uploads one. Input validation uses `strings.Split(path, ".")[1]` (`:39,:44`), which breaks on paths with extra dots and panics with none |
| 10 | Capacitor regeneration (only `type: capacitor`) | `cmd/build.go:96-103` | `src/` contents; Node/npm and Capacitor on remote `PATH`; `LANG=en_US.UTF-8` | fresh `ios/` directory via `rm -rf ios`, `npx cap add ios`, `npx cap sync ios` | remote macOS | Yes: `cap add ios` generates an Xcode project and runs CocoaPods (`pod install`), both macOS tools. Node and Capacitor themselves are cross-platform. `PATH` is forced to `/bin:/usr/bin:/usr/local/bin:/sbin` (Intel Homebrew prefix; Apple-silicon `/opt/homebrew/bin` is absent) |
| 11 | pbxproj signing patch | `cmd/build.go:109`, `xcode.py:1-19` | `python3 xcode.py <src>/<project> <profile specifier> <team id>`; Python `pbxproj` module (`pip3 install pbxproj`, `xcode.py:2`); script resolved relative to the SSH login directory, never uploaded by iNIX | edited `project.pbxproj`: manual signing, `iPhone Distribution` identity, profile specifier, team, all under `[sdk=iphoneos*]` | remote macOS (by deployment) | Logic is pure Python and portable. Content is iOS-only (`iphoneos*`). Usage text names a different script (`xcode.py:8`) and the argument check is `< 5` for 3 real arguments (works only because `argv[0]` counts, and `argv[4]` is unused) |
| 12 | Keychain unlock | `cmd/build.go:110-111` | two hard-coded passwords (see findings); `login.keychain` | unlocked keychains | remote macOS | Yes (`security`) |
| 13 | `xcodebuild clean` | `cmd/build.go:112` | `-workspace`, `-scheme`, `-destination generic/platform=iOS` | clean state | remote macOS | Yes: `xcodebuild` |
| 14 | `xcodebuild archive` | `cmd/build.go:113` | same; `-archivePath App.xcarchive` (fixed name) | `src/App.xcarchive` | remote macOS | Yes: Xcode, iOS SDK, Apple compilers, asset and interface compilers, `codesign` and others run inside `xcodebuild` |
| 15 | Export options | `cmd/build.go:125-141,143-153,196` | `app_id`, `provisioning_profile`; fixed method `ad-hoc`, `compileBitcode=false`, `stripSwiftSymbols=true`, thinning `<none>` | `src/archive.plist` on remote | generated on client | Plist is generated locally (portable); `teamID` and `signingStyle` keys are absent |
| 16 | OTA manifest | `cmd/build.go:155-197` | URL `https://<S3_HOST>/<app_id>/<scheme>.ipa`, bundle id, title | `src/output/<scheme>.plist` on remote | generated on client | No (but see mismatch in 3.2) |
| 17 | Export | `cmd/build.go:199` | `xcodebuild archive -archivePath App.xcarchive -exportArchive -exportOptionsPlist ./archive.plist -exportPath output -allowProvisioningUpdates .` | intended: `src/output/<scheme>.ipa` | remote macOS | Yes: `xcodebuild -exportArchive` (re-signing, thinning, IPA packaging). Command mixes `archive` with `-exportArchive` and ends with a stray `.`. Result and error are discarded, so a failed export is silent |
| 18 | Upload to R2/S3 | `cmd/build.go:201`, `upload.py:10-35` | `python3 upload.py <app_id> <scheme>`; `boto3` on the remote; credentials embedded in the script (see findings); reads `<cwd>/Desktop/<app_id>/src/output/<scheme>.ipa` and `.../src/<scheme>.plist` | objects `<app_id>/<scheme>.ipa` and `.plist` in a Cloudflare R2 bucket; JSON on stdout | remote macOS (by deployment; code is portable) | Python is portable. Runs on the Mac because it reads the IPA from there. Relies on the SSH login directory being the user home |
| 19 | Install link and QR | `cmd/build.go:207-218`, `upload.py:32-35` | JSON `{success,url}`; `itms-services://?action=download-manifest&url=https://<domain>/...` | terminal QR code for OTA install | client | No. Install itself requires an iOS device. The host name in `upload.py:34` is hard-coded, independent of `S3_HOST`. `uploadResponse.Success` is never checked |
| 20 | Cleanup | `cmd/cleanupServer.go:33-37` | `app_id` | deleted keychain, profile and project folder | remote macOS | Yes (`security delete-keychain`) |
| 21 | CLI release build | `.github/workflows/release.yml:13,19-26` | GitHub-hosted Ubuntu runner (`:13`), Go `^1.20`; `GOOS/GOARCH` = linux/arm64, linux/amd64, darwin/amd64 | three binaries attached to a release | GitHub-hosted Linux | No. Builds the CLI only, not Apple apps. No darwin/arm64 target. No tests or lint. Third-party action pinned to `@latest` (`:30`). Uses a GitHub-hosted runner although the repository is private; repository policy requires the self-hosted runner label |

### 3.2 Inconsistencies found in the pipeline

These are existing defects, recorded for later tasks. None were fixed.

1. **Manifest path mismatch.** The client uploads the manifest to `src/output/<scheme>.plist` (`cmd/build.go:197`), but `upload.py:27` reads `src/<scheme>.plist`. Unless `-exportPath output` produces a plist, the second `upload_file` would fail. Not verified by running.
2. **Silent export failure** (stage 17): return values discarded.
3. **Duplicate commands**: `vm-setup` and `install-dependencies` have identical bodies.
4. **`Customised-Boot.sh` is not in this repository.** It exists only in the cloned fork, so the VM definition (CPU model, firmware, disk layout, port forwarding for SSH) is not reviewable from this repo.
5. **Colour helper bug**: `blue` is defined with `color.FgRed` (`internal/dependencies.go:19`).
6. **Config validation returns `nil, nil`** after printing an error when `app_id`, `S3_HOST` or `host` is empty (`internal/config.go:47-60` return `err`, which is `nil` there), so callers dereference a nil config and panic.
7. **`CreateInixConfig` default type** is `swift` (`internal/config.go:94`), but the `swift` type has no branch in `build`: it skips Capacitor and goes straight to patch and archive. The `workspace` default is an `ios/App/...` Capacitor layout.
8. **Remote prerequisites are undocumented and not installed by iNIX**: Xcode, command line tools, Node, npm, CocoaPods, `pbxproj`, `boto3`, and the two Python scripts placed in the SSH login directory. The README is a single heading.
9. **Hard-coded remote user and home layout** (`dynacom`, `<mac-home>/Desktop/...`) at `cmd/build.go:37,49,88,196-197`, `cmd/cleanupServer.go:23-24,27`, `cmd/setupProject.go:61,74-76`.
10. **`go.mod` module path** `inix/inix` and imports `inix/inix/internal` do not match the repository layout (`main.go:3`); `go build` works only with that module name.

## 4. Existing iOS behaviour (implemented)

- Destination is fixed: `-destination generic/platform=iOS` (`cmd/build.go:112-113`).
- Signing patch keys are `[sdk=iphoneos*]` (`xcode.py:13,15,17`) and the identity string is `iPhone Distribution`.
- Export method is `ad-hoc` (`cmd/build.go:130`): no App Store, enterprise, development, macOS Developer ID or notarisation path.
- Distribution is over-the-air through an `itms-services` manifest and an R2 bucket (`upload.py:34`).
- Application types are `swift` and `capacitor` (`internal/config.go:14-15`). Capacitor support is limited to `cap add ios` and `cap sync ios` (`cmd/build.go:99-100`); there is no native plugin handling, no explicit `pod` invocation outside what Capacitor does, and no Capacitor version pinning.
- Whether any of this works with a current Xcode or SDK is unverified. The code pins no Xcode, SDK or toolchain version.

## 5. Absent platform support

A search of all tracked files (excluding `TASKS.md`) for `ipad`, `tvos`, `watchos`, `visionos`, `macos`, `catalyst`, `SUPPORTED_PLATFORMS`, `iphoneos` and `platform=` matches only the iOS lines in section 4.

| Platform | Status in repo | Evidence |
|---|---|---|
| iOS | Implemented (unverified against current SDK) | section 4 |
| iPadOS | Absent. No `TARGETED_DEVICE_FAMILY` handling and no iPad destination. A universal iOS app archived for `generic/platform=iOS` would carry iPad support only if the Xcode project declares it; iNIX neither sets nor checks it | no match in source |
| macOS | Absent as a build target. macOS appears only as the **host** of the build (guest VM and SSH target). No `generic/platform=macOS`, no Developer ID, no notarisation, no `.app`/`.pkg`/`.dmg` export | no match |
| tvOS | Absent | no match |
| watchOS | Absent (no companion-app or extension handling) | no match |
| visionOS | Absent | no match |
| Mac Catalyst | Absent | no match |
| Simulator destinations | Absent. Device archive only | `cmd/build.go:112-113` |

Absence of code is the finding. It does not show that any platform is infeasible or feasible on Linux. Capacitor in particular is an iOS/Android/web framework; its inclusion in the repo says nothing about tvOS, watchOS or visionOS support (consistent with the caution in row 3.INIX-017).

## 6. Host requirement roll-up

| Layer | Requirement | Apple-dependent? |
|---|---|---|
| iNIX CLI itself | Go; builds for linux/amd64, linux/arm64, darwin/amd64 | No |
| VM bootstrap | x86-64 Linux, Intel VT-x with nested virtualisation, KVM, 16 GiB RAM, 4 CPUs, 128 GiB disk, GUI session, apt | No for the host; Yes for the macOS guest image |
| macOS guest | Pre-built macOS images from a private URL; legacy-mac-vm fork | Yes: this is a macOS execution environment, i.e. a macOS stage, so it does not satisfy the board's "no macOS stage" rule even though the host CPU is x86-64 |
| Build, sign, export | `xcodebuild`, `security`, `codesign`, Xcode SDKs, Keychain, CocoaPods (via Capacitor) | Yes, all |
| Helpers | Python 3, `pbxproj`, `boto3`, Node/npm | Portable software, but deployed on the Mac |
| Publish | Cloudflare R2, `itms-services` OTA | R2 is a remote service; OTA install needs an iOS device |

## 7. Security findings

Values are deliberately not reproduced. Rotation and removal are out of scope here and belong to the follow-up in row 5.INIX-005 (see its Notes in `TASKS.md`).

| # | Location | Finding |
|---|---|---|
| S1 | `upload.py:12` | Object-storage access key ID: credential present, redacted |
| S2 | `upload.py:13` | Object-storage secret access key: credential present, redacted |
| S3 | `upload.py:11` | Account-specific storage endpoint URL embedding an account identifier: sensitive identifier present, redacted. Bucket name at `upload.py:16` and public domain at `:34` are also environment-specific |
| S4 | `cmd/build.go:110` | Keychain password hard-coded in a command string (login keychain): credential present, redacted. Also exposed in remote process listings and in the CLI log output |
| S5 | `cmd/build.go:111`, `cmd/setupProject.go:90` (used at `:93`, `:95`, `:96`) | Keychain password hard-coded (project keychain, also reused as the `security import -P` passphrase): credential present, redacted. Weak, shared across all apps |
| S6 | `internal/lib.go:56,62` | Every remote command is logged in full by `RunCommand`, so S4 and S5 are printed to the terminal and any CI log on each run |
| S7 | `internal/lib.go:110` | SSH host key verification disabled (`InsecureIgnoreHostKey`): man-in-the-middle exposure for signing material and commands |
| S8 | `cmd/setupProject.go:96` | `security import ... -A` grants all applications keychain access without prompt |
| S9 | `inix.json:6,9` | Apple developer team identifier and a remote host address are committed: environment identifiers, redacted. Not secrets in themselves, but they identify the signing team and the build machine |
| S10 | git history | The S1 and S2 values were introduced in an earlier commit and remain in history. Removal from the working tree alone will not remove them; any remediation must assume they are compromised |
| S11 | `.gitignore:1` | Ignores only `inix`; `inix.json`, `.cer`, `.mobileprovision`, `*.keychain-db` and key files are not ignored |
| S12 | `cmd/build.go:74-80` | Source tarball is created with `os.CreateTemp` in the default temp directory and never removed; it can contain `.env` files or other secrets from the project, subject only to user-supplied excludes |
| S13 | `internal/dependencies.go:44` | Unpinned third-party repository cloned and its `Customised-Boot.sh` executed with the user's privileges; image URLs are user-typed and not checksum-verified (`:127,136`) |

No private key, `.p12`, `.p8`, provisioning profile or SSH key file is tracked.

## 8. Findings relevant to other rows

- 1.INIX-002/003: no platform or SDK matrix exists; the only SDK reference is the implicit one chosen by whatever Xcode is on the Mac.
- 5.INIX-005: S1 to S13 above, plus the remote tool list in 3.2 item 8.
- 3.INIX-017: Capacitor flow is `cap add ios` plus `cap sync ios` only, with CocoaPods implied.
- 9.INIX-045 and 10.INIX-057: the old stages (SSH, `security`, `xcodebuild`, `-exportArchive`) are macOS-native; the only reusable ideas are the manifest/plist generation, tar upload, config schema (`internal/config.go:18`) and OTA publish step.

## 9. Not done

- Nothing was built, executed or tested; the VM image, fork script and remote Mac were not available.
- `legacy-mac-vm` fork contents (`Customised-Boot.sh`) were not inspected.
- Not verified that the credentials listed are live, and no network call was made.
