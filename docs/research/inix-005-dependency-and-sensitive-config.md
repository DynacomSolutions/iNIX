# INIX-005: dependency and sensitive configuration inventory

- Board row: 1.INIX-005 (`TASKS.md`)
- Revision inspected: `main` at `504609b`
- Input: the 1.INIX-001 audit (`docs/research/inix-001-build-path-audit.md`, PR #9). Its findings S1 to S13 are re-checked here against source and git history.
- Method: static reading plus `git log --all -S<value>` run with each value held in a shell variable, so only commit hashes and file names were printed. Nothing was built or run, no network call was made, and no credential was tested for liveness.
- Credential policy: no credential value appears in this document. Entries are referred to by `file:line` only.

## 1. Dependency inventory

### 1.1 Go toolchain and modules (`go.mod`)

Module `inix/inix`, `go 1.20`. CI uses `go-version: '^1.20'`. Go 1.20 is long out of upstream support and the module list dates from mid-2023. No vulnerability scan (`govulncheck`) was run.

Direct requirements:

| Module | Version | Used for |
|---|---|---|
| `github.com/cavaliergopher/grab/v3` | v3.0.1 | image download (`internal/dependencies.go`) |
| `github.com/fatih/color` | v1.15.0 | terminal colour |
| `github.com/go-git/go-git/v5` | v5.7.0 | clone of the legacy-mac-vm fork |
| `github.com/manifoldco/promptui` | v0.9.0 | interactive URL prompt |
| `github.com/mdp/qrterminal/v3` | v3.1.1 | QR code for the OTA link |
| `github.com/pkg/sftp` | v1.13.5 | source upload |
| `github.com/schollz/progressbar/v3` | v3.13.1 | progress bar |
| `github.com/shirou/gopsutil` | v3.21.11+incompatible | RAM, CPU and disk checks |
| `github.com/spf13/cobra` | v1.7.0 | CLI |
| `golang.org/x/crypto` | v0.9.0 | SSH client |

Imported directly in source but marked indirect in `go.mod`: `golang.org/x/term` v0.8.0 (passphrase prompt, `internal/lib.go`) and `github.com/goreleaser/fileglob` v1.3.0 (exclude globs). `go mod tidy` in CI will move them.

Indirect requirements:

| Module | Version |
|---|---|
| `github.com/Microsoft/go-winio` | v0.5.2 |
| `github.com/ProtonMail/go-crypto` | v0.0.0-20230518184743-7afd39499903 |
| `github.com/acomagu/bufpipe` | v1.0.4 |
| `github.com/chzyer/readline` | v0.0.0-20180603132655-2972be24d48e |
| `github.com/cloudflare/circl` | v1.3.3 |
| `github.com/emirpasic/gods` | v1.18.1 |
| `github.com/go-git/gcfg` | v1.5.1-0.20230307220236-3a3c6141e376 |
| `github.com/go-git/go-billy/v5` | v5.4.1 |
| `github.com/go-ole/go-ole` | v1.2.6 |
| `github.com/gobwas/glob` | v0.2.3 |
| `github.com/golang/groupcache` | v0.0.0-20210331224755-41bb18bfe9da |
| `github.com/goreleaser/fileglob` | v1.3.0 |
| `github.com/imdario/mergo` | v0.3.15 |
| `github.com/inconshreveable/mousetrap` | v1.1.0 |
| `github.com/jbenet/go-context` | v0.0.0-20150711004518-d14ea06fba99 |
| `github.com/kevinburke/ssh_config` | v1.2.0 |
| `github.com/kr/fs` | v0.1.0 |
| `github.com/mattn/go-colorable` | v0.1.13 |
| `github.com/mattn/go-isatty` | v0.0.19 |
| `github.com/mattn/go-runewidth` | v0.0.14 |
| `github.com/mitchellh/colorstring` | v0.0.0-20190213212951-d06e56a500db |
| `github.com/pjbgf/sha1cd` | v0.3.0 |
| `github.com/rivo/uniseg` | v0.2.0 |
| `github.com/sergi/go-diff` | v1.1.0 |
| `github.com/skeema/knownhosts` | v1.1.1 |
| `github.com/spf13/pflag` | v1.0.5 |
| `github.com/stretchr/testify` | v1.8.4 |
| `github.com/tklauser/go-sysconf` | v0.3.11 |
| `github.com/tklauser/numcpus` | v0.6.0 |
| `github.com/xanzy/ssh-agent` | v0.3.3 |
| `github.com/yusufpapurcu/wmi` | v1.2.3 |
| `golang.org/x/net` | v0.10.0 |
| `golang.org/x/sys` | v0.9.0 |
| `golang.org/x/term` | v0.8.0 |
| `gopkg.in/warnings.v0` | v0.1.2 |
| `rsc.io/qr` | v0.2.0 |

`go.sum` is committed (196 lines), so Go dependencies are hash-pinned. `knownhosts` arrives only through go-git; iNIX itself does not use `known_hosts` (see C10).

### 1.2 Python imports (run on the remote macOS host)

| File | Imports | Source | Pinned? |
|---|---|---|---|
| `upload.py:1-4` | `boto3`, `sys`, `os`, `json` | `boto3` from PyPI, assumed preinstalled on the Mac | No version recorded |
| `xcode.py:4-5` | `pbxproj` (`XcodeProject`), `sys` | `pip3 install pbxproj` (comment at `xcode.py:2`) | No version recorded |

`xcode.py:1` has an Intel-Homebrew shebang path; the build invokes `python3` (`cmd/build.go:109,201`). Neither script is uploaded by iNIX; both must already be in the SSH login directory.

### 1.3 External tools and binaries

| Tool | Where invoked | Runs on | Apple or macOS only? | Installed by iNIX? |
|---|---|---|---|---|
| `sudo`, `apt-get` (update, install) | `internal/dependencies.go:61,78` | Linux worker | No (Debian/Ubuntu only) | n/a |
| apt packages `cpu-checker qemu uml-utilities virt-manager git wget libguestfs-tools p7zip-full make dmg2img` | `internal/dependencies.go:58` | Linux worker | No | Yes, through apt |
| `usermod` for `kvm`, `libvirt`, `input` groups | `internal/dependencies.go:97` | Linux worker | No | n/a |
| `kvm-ok` | `internal/system.go:128` | Linux worker | No | via `cpu-checker` |
| `cat /sys/module/kvm_intel/parameters/nested` | `internal/system.go:139` | Linux worker | No (Intel only) | n/a |
| `bash`, `command -v apt-get/dnf/pacman` | `internal/system.go:150` | Linux worker | No | n/a |
| `bash -c "cd legacy-mac-vm && ./Customised-Boot.sh"` | `internal/system.go:117`, `cmd/bootVm.go:18` | Linux worker | Boots a macOS guest | Script comes from the third-party fork |
| QEMU/KVM (inside `Customised-Boot.sh`, not in this repo, not inspected) | fork | Linux worker | Hosts a macOS guest | Package `qemu` |
| SSH (Go library, not the `ssh` binary) | `internal/lib.go:91` | client | No | n/a |
| `tar -xvf`, `rm -rf`, `mkdir -p`, `cp` | `cmd/build.go:93,98`, `cmd/setupProject.go:97-98`, `cmd/cleanupServer.go:36` | remote macOS | No | n/a |
| `npx cap add ios`, `npx cap sync ios` (Node, npm, Capacitor) | `cmd/build.go:99-100` | remote macOS | Node and Capacitor are portable; `cap add ios` creates an Xcode project and runs CocoaPods | No; Capacitor version unpinned |
| CocoaPods (`pod install`, implicit via Capacitor) | not called directly | remote macOS | Ruby gem working on Xcode projects | No |
| `python3` | `cmd/build.go:109,201` | remote macOS | No | No |
| `security` (`create-keychain`, `list-keychains`, `unlock-keychain`, `import`, `delete-keychain`) | `cmd/build.go:110-111`, `cmd/setupProject.go:93-96`, `cmd/cleanupServer.go:34` | remote macOS | Yes (macOS Keychain) | n/a |
| `/usr/bin/codesign` (trusted via `-T`) | `cmd/setupProject.go:96` | remote macOS | Yes | n/a |
| `xcodebuild` (`clean`, `archive`, `-exportArchive`) | `cmd/build.go:112,113,199` | remote macOS | Yes (Xcode, SDKs, compilers, resource compilers) | No; Xcode version unpinned |
| `~/Library/MobileDevice/Provisioning Profiles/` | `cmd/setupProject.go:98` | remote macOS | Yes (macOS path) | n/a |
| `itms-services` OTA install | `upload.py:34` | iOS device | Yes | n/a |

`vm-setup` asks for an image URL with `promptui` (`internal/dependencies.go:114`), so it cannot run unattended.

### 1.4 Remote repositories, URLs and services

| Item | Location | Kind | Pinned or verified? | Notes |
|---|---|---|---|---|
| `github.com/legacy-mac-vm-repo` | `internal/dependencies.go:44-45` | third-party GitHub fork, cloned with `Depth: 1` from the default branch | No commit, tag or hash | Its `Customised-Boot.sh` is executed (`internal/system.go:117`). Supply-chain exposure |
| Mac VM images `mac_hdd_ng2.img`, `BaseSystem.img` | `internal/dependencies.go:114,127,136` | download from a URL typed by the user | No checksum, no signature, scheme not checked | Provenance, macOS version and licence are not recorded |
| Cloudflare R2 object storage | `upload.py:10-16` | remote service (S3-compatible API) | n/a | Endpoint, bucket and credentials embedded; see section 2 |
| Public OTA host | `upload.py:34` | hard-coded public domain | n/a | Independent of `S3_HOST` |
| `S3_HOST` | `inix.json:12`, `cmd/build.go:183` | environment-specific host used in the manifest URL | n/a | Required config (`internal/config.go`) |
| Apple developer services | `xcodebuild -allowProvisioningUpdates` (`cmd/build.go:199`) | implicit contact using the Mac's signed-in Xcode account | n/a | Remote service dependency; the board requirement excludes remote Apple build services |
| Apple plist DTD | `cmd/build.go:156` | DOCTYPE reference in generated plists | n/a | Identifier, not fetched by iNIX |
| Contact address in prompt text | `internal/dependencies.go:115` | email for image access | n/a | Process dependency |

### 1.5 GitHub Actions (`.github/workflows/release.yml`)

| Line | Item | Ref | Pin status |
|---|---|---|---|
| 13 | runner | floating GitHub-hosted Ubuntu label | Unpinned. The repository is private, and policy requires the self-hosted runner label |
| 15 | `actions/checkout` | `@v3` | Mutable major tag, not a commit SHA |
| 16 | `actions/setup-go` | `@v3` | Mutable major tag, not a commit SHA. `go-version: '^1.20'` (line 18) also floats |
| 30 | `marvinpinto/action-automatic-releases` | `@latest` | Floating tag on a third-party action. Highest risk: it receives the repository token (line 34). No explicit `permissions:` block |
| 20 | `go mod tidy` before build | n/a | Rewrites `go.mod` and `go.sum` in CI, so builds are not from the committed module graph |

`.github/CODEOWNERS` assigns the repository to `@DynacomSolutions/inix-admins`. The workflow runs on `workflow_dispatch` only and has no test, lint or secret-scan job.

## 2. Sensitive configuration inventory

"In history" means the value (or text) appears in at least one commit, found with `git log --all -S`. Every commit named is an ancestor of `origin/main`, so each value is in the shared history. "Exposure" assumes a private repository readable by every collaborator, CI runner and clone.

| ID | Location | Kind | In history? (commits) | Exposure | Required remediation |
|---|---|---|---|---|---|
| C1 | `upload.py:12` | Object-storage access key ID (credential) | Yes: `943b03a`; file `upload.py` | Every clone, and the remote Mac where the script is copied | Verified revoked (401 on HeadBucket, 2026-10-17); no rotation row needed. Still remove from code and load from environment (1.INIX-069) |
| C2 | `upload.py:13` | Object-storage secret access key (credential) | Yes: `943b03a`; file `upload.py` | As C1 | As C1 (same verification covers the pair) |
| C3 | `upload.py:11` | R2 endpoint URL embedding an account identifier | Yes: `943b03a` | Identifies the storage account | Move to environment or config |
| C4 | `upload.py:16` | R2 bucket name | Likely: `943b03a` onwards (match shares commits with the `S3_HOST` value) | Environment-specific identifier | Move to config |
| C5 | `upload.py:34` | Public OTA domain, hard-coded | Likely: `943b03a` onwards | Not secret; couples code to one deployment | Derive from config |
| C6 | `cmd/build.go:110` | Login keychain password in a command string | Yes: `b4392e8`, `2c930a8`, `5d519f4`, `594125f`; files `cmd/build.go`, `cmd/cleanupServer.go`, `cmd/setupProject.go` | Also in process listings on the Mac and in terminal and CI logs (C9) | Owner changes the keychain passwords on the macOS build host if it still exists (1.INIX-068); then read from environment or prompt (1.INIX-069) |
| C7 | `cmd/build.go:111` | Project keychain password, a hard-coded literal | Yes: `2c930a8`, `594125f`; files `cmd/build.go`, `cmd/setupProject.go` | As C6 | As C6; use a per-project generated password |
| C8 | `cmd/setupProject.go:90` (used at `:93`, `:95`, `:96`) | Keychain password literal, reused as the `security import -P` passphrase | Yes: `2c930a8`, `594125f` | As C6; one value protects every app's keychain and import | As C7 |
| C9 | `internal/lib.go:56,62` | Logging of full remote command strings, which include C6 to C8 | Code pattern | Terminal output, CI logs and redirected logs hold credentials on every run | Stop logging commands or redact them (1.INIX-070) |
| C10 | `internal/lib.go:110` | SSH host-key verification disabled (`InsecureIgnoreHostKey`) | Code pattern | A man-in-the-middle can capture signing material and commands | Verify against `known_hosts` or a pinned key (1.INIX-070) |
| C11 | `cmd/setupProject.go:96` | `security import ... -A` grants every application access to the imported key | Code pattern | Weakens keychain protection of the signing key | Restrict to `-T /usr/bin/codesign`; revisit when the signing path is redesigned |
| C12 | `inix.json:6` | Apple developer team ID | Yes: `2c930a8`; file `inix.json` | Identifier, not a secret; reveals the signing team | Commit a placeholder only; keep real values in a local ignored file |
| C13 | `inix.json:9` | Build host network address | Yes: `5ab5095`, `5d519f4`, `594125f`; files `cmd/build.go`, `cmd/cleanupServer.go`, `cmd/setupProject.go`, `inix.json` | Identifies the build machine | As C12 |
| C14 | `inix.json:12` (`S3_HOST`) | Environment-specific host | Likely: `af2d282`, `943b03a`, `45bbcf0` | Identifier | As C12 |
| C15 | `cmd/build.go:37,49`, `cmd/cleanupServer.go:23-24`, `cmd/setupProject.go:61` | Hard-coded remote user name and home path | Yes (from the original build command) | Identifier; couples the tool to one account | Make configurable |
| C16 | `.gitignore:1` | Ignores only `inix`; `inix.json`, `.cer`, `.mobileprovision`, `*.keychain-db`, `.p12`, `.p8`, private keys and `.env` are not ignored | n/a | Risk of future accidental commits | Extend `.gitignore`; add a secret scan to CI and a local hook |
| C17 | `cmd/build.go:74-80` | Source archive written with `os.CreateTemp` and never removed; may contain `.env` or other secrets from the project | n/a | Local temp directory | Delete the temp file; exclude `.env` and key files by default |
| C18 | `internal/config.go:26-27,75-77` | SSH private key path (default under `~/.ssh`); key material is read, not stored | No key tracked | Path is user-local; passphrase is prompted (`internal/lib.go:76`) | None for storage; pair with C10 |
| C19 | `internal/dependencies.go:114-136,151` | User-entered image URL, which may carry access tokens; printed back to the terminal | n/a | Terminal and CI logs | Do not echo the URL; document how access is granted |
| C20 | `.github/workflows/release.yml:34` | Repository token passed to a floating third-party action | n/a | Release-write token exposed to code at `@latest` | Pin to a commit SHA; set `permissions:` explicitly |

Not present: no `.p12`, `.p8`, `.mobileprovision`, `.cer`, keychain file or SSH key file is tracked (`git ls-files` checked by name).

Because C1 to C8 are in history reachable from `origin/main`, removing them from the working tree does not remove them. Rotation is the primary control. Rewriting history would not help existing clones and is a separate decision for the owner.

### Liveness check of the R2 key pair

On 2026-10-17 04:45 ICT the driver ran a read-only `aws s3api head-bucket` call against the endpoint embedded in `upload.py`, using the key pair embedded in the same file. Result: HTTP 401 Unauthorized, so the pair is revoked or invalid. Values were not recorded. The keychain passwords were not tested (the macOS host was not available). Because the R2 pair is dead, no rotation row exists for it; the values remain in git history, and no history purge is planned.

## 3. Safe test configuration (proposal, nothing implemented)

1. Credentials come from environment variables or a file under the owner's `~/.secrets` directory, never from the repository and never from command lines (use stdin or the environment so values do not appear in `ps`).
2. The committed `inix.json` becomes an example with placeholders (`example.invalid` hosts, a fake team ID). A local, git-ignored file holds real values.
3. Tests use a dummy S3-compatible endpoint (a local fake) and a throw-away keychain password generated per run.
4. Test logs pass through a redaction filter before being saved as evidence, matching the board rule to sanitise logs.
5. A secret-scanning check runs in CI and as a local hook. Tool choice belongs to the follow-up row.

## 4. Follow-up rows added to `TASKS.md`

| Row | Purpose | Status |
|---|---|---|
| 1.INIX-068 | Owner changes the exposed keychain passwords on the macOS build host, if it still exists | `blocked_on_owner` |
| 1.INIX-069 | Remove hard-coded credentials from code and load them from the environment | `todo`, no dependency |
| 1.INIX-070 | Stop logging full remote commands and enable SSH host-key checking | `todo` |

C11 to C17, C19 and C20 are lower severity and have no row yet. Fold them into 1.INIX-069 or 1.INIX-070, or into the replacement-backend design (11.INIX-057), as the owner prefers.

## 5. Not done

- Only the R2 key pair was tested for liveness (section 2, revoked). The keychain passwords were not tested; assume they are valid until changed.
- `Customised-Boot.sh` and the legacy-mac-vm fork were not inspected.
- No vulnerability scan of Go modules or PyPI packages was run.
- History was searched in this repository's refs only. Forks, CI logs and the Mac's shell history were not examined.
- Rows marked "Likely" were matched by text equality with short, non-unique strings, so history presence is probable, not certain.
