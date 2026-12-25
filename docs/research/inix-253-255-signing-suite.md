# INIX-253 to 255: Apple codesign hand-off, versioned frameworks and sealed profiles in the signing suite

Rows 8.INIX-253, 8.INIX-254, 8.INIX-255. Date 2026-10-19. x86-64 Linux, rcodesign 0.29.0, openssl. Verdict: **8.INIX-254 and 8.INIX-255 done on Linux; 8.INIX-253 run on the macOS VM on 2026-10-19 (section 3)**. Nothing was submitted to any Apple service.

Files: `scripts/signing/suite.py` (extended), `scripts/signing/adhoc.py` (`versioned`, `layout`, `check_versioned`), `scripts/signing/vm_codesign.sh`, `scripts/signing/codesign_compare.py`, `.github/workflows/codesign-verify.yml`, results `docs/research/inix-253-255-results.json`. Runner cells: `signing-suite-selftest` (extended), `signing-codesign-compare-selftest` (new), `signing-suite-run` (unchanged command; now also covers the new cases).

## 1. 8.INIX-254: macOS frameworks with Versions symlinks

The macOS lab has no framework, so `stage_versioned_framework` adds `Contents/Frameworks/Lab.framework` in Apple's layout: `Versions/A/{Lab,Resources/Info.plist,Resources/data.txt}`, `Versions/Current -> A`, and root symlinks `Lab -> Versions/Current/Lab` and `Resources -> Versions/Current/Resources`.

rcodesign 0.29.0 findings:

- `rcodesign sign --exclude '**' Lab.framework` prints "leaving nested bundle Versions/A" and signs nothing. The suite's usual per-path call therefore leaves a versioned framework unsigned.
- Signing the framework directory without `--exclude` signs `Versions/A`, but `--code-signature-flags` applies to the framework root only, so the executable gets ADHOC without RUNTIME. Signing `Versions/A` itself (`sign_path`) gives `ADHOC | RUNTIME`, writes `Versions/A/_CodeSignature/CodeResources` and seals `Resources/Info.plist` and `Resources/data.txt` by file.
- The app's own `CodeResources` seals `Frameworks/Lab.framework` by cdhash like every other macOS nested bundle.

Verifier: `adhoc.layout` resolves `Versions/Current` (root = `Versions/<current>`, Info at `Resources/Info.plist`), so every existing check (CodeDirectory pages, Info and Resources slots, sealed files, unsealed files, flags, entitlements) runs on the current version. `adhoc.check_versioned` adds what no `CodeResources` seals, the symlink skeleton: `Versions/Current` names a real directory, no other version exists, the framework root holds only `Versions` and symlinks of the form `Versions/Current/...` that resolve to existing files inside the current version, and the executable and `Resources` symlinks exist (`Resources` is a directory).

Tamper cases added (macOS, both signers, all rejected for the expected reason): root file added; executable symlink replaced by a copy; `Resources` symlink retargeted outside; `Resources` symlink removed; `Current` retargeted to a copy of A; a second version added; sealed resource changed; resource added; `_CodeSignature` removed. The generic nested cases (executable byte, `Info.plist` edit, removal, re-signing with other flags) now also run against the framework. macOS: 37 cases (ad hoc) and 40 (identity), up from 24 and 27.

## 2. 8.INIX-255: embedded profile sealed and checked against the entitlements

For the identity signer on iOS, tvOS, watchOS and visionOS, every app and extension gets a throwaway `embedded.mobileprovision` (`fake_apple.download_profile`: development, wildcard App ID `TESTTEAM01.*`, the lab app group, one device) before signing, so `CodeResources` seals it. `check_profile` then, per app and extension: requires the file and its `hash2` seal; parses the entitlements the binary was signed with (slice 0 of `rcodesign print-signature-info`); and runs `scripts/signing/check.py` on them with the bundle's own `CFBundleIdentifier`, the throwaway leaf certificate and the throwaway root. The control accepts on all four targets (capabilities App Groups, App ID, Team, Debugging).

Six tamper cases per iOS-family identity bundle, all rejected: profile byte flipped, removed, swapped for another valid profile (all caught by the file seal); and three where the root is re-signed after the profile change, so the seal is consistent and only the profile rules can object: profile without the app group ("not granted by the profile"), profile for another certificate ("not in the profile DeveloperCertificates"), expired profile. iOS 26, tvOS 22, watchOS 26, visionOS 22 identity cases.

Limit: the profile is a throwaway signed by the fake Apple root, one wildcard profile reused for every item (real extensions have their own App IDs and profiles), and the signing certificate is the one the suite signed with rather than one read from the CMS. macOS embeds `embedded.provisionprofile` in `Contents/` and is not covered.

## 3. 8.INIX-253: Apple's codesign on the macOS VM

Run 2026-10-19 on the `mac-vm-apple` runner (macOS 26.0 build 25A354, arm64, Xcode 26.0), workflow `codesign verify` run 39162342711, dispatched from main with `ref` set to a temporary carrier branch that held only `cs-artefacts/` (deleted afterwards). The export is `suite.py run --export` from current main; its results equal the committed `inix-253-255-results.json`. Nothing was sent to an Apple service. Log: `docs/research/inix-253-codesign-verify.log` (the temporary directory of the VM is replaced by `<tmp>`); `codesign_compare.py LOG` summarises it and `suite.py --self-test` plus the cell `signing-codesign-compare-selftest` read it.

`suite.py run --export DIR` writes `<target>-adhoc.tgz`, `<target>-identity.tgz` and `<target>-unsigned.tgz` (symlinks kept), an `.items` list each and the throwaway `root.pem`. `scripts/signing/vm_codesign.sh DIR` prints, between the INIX-253 markers, `codesign --verify --deep --strict --verbose=4` and the root `CodeResources` for every signed bundle, and per item `--verify --strict`, `-dvv` and `-d --entitlements :-`; then it signs each unsigned lab ad hoc with Apple's `codesign` (nested first, `-s -`) and prints the resulting `CodeResources`.

### Results

| Bundle | `--verify --deep --strict` | Entitlements equal `suite.expected_ents` |
|---|---|---|
| ios-adhoc | valid on disk, satisfies its Designated Requirement | 8 of 8 items |
| tvos-adhoc | valid | 2 of 2 |
| macos-adhoc | valid (all six nested items prepared and validated) | 6 of 6 |
| watchos-adhoc | valid | 3 of 3 |
| visionos-adhoc | valid | 2 of 2 |
| every `-identity` bundle (iOS, tvOS, macOS, watchOS, visionOS) | exit 1, `CSSMERR_TP_NOT_TRUSTED` | not readable, see below |

- **Ad hoc: Apple accepts everything rcodesign signed**, including the hardened-runtime flags (`adhoc,runtime` on macOS items), the sealed resources and the nested seals. No ad hoc bundle needed a suite change.
- **Identity bundles: the expected trust failure** (throwaway root). Beyond the verdict, Apple's `-dvv` reports `Authority=(unavailable)`, and on 17 items `-d --entitlements :-` warns "binary contains an invalid entitlements blob" and prints none (`flags=0x0(none)` on the iOS-family items, `0x10000(runtime)` without the ad hoc bit on macOS). So Apple does not show the CodeDirectory flags, Info binding or entitlements of a signature whose chain it cannot trust; whether the blobs themselves are well formed is settled only by the ad hoc twins above, which carry the same blobs and are accepted. A real Apple chain (8.INIX-143) is needed to see Apple's verdict on identity signatures.
- **Nested seal style, from Apple's own ad hoc signing of the unsigned labs**: for the iOS family (iOS, tvOS, watchOS, visionOS) Apple seals nested bundles **file by file** in the root `CodeResources` (`files2` entries for the contents of each `.appex`, `.framework` and the watch `.app`, with the nested `_CodeSignature/CodeResources`), the same style as rcodesign. For macOS Apple seals every nested bundle (`.app`, `.bundle`, `.framework`, `.xpc`) by **cdhash**, as rcodesign does.
- **Versions/A framework**: the rcodesign-signed `Lab.framework` (signed at `Versions/A`) verifies on its own and inside the app (`valid on disk`, `satisfies its Designated Requirement`, `adhoc,runtime`, Sealed Resources version 2, files=2). Apple's own ad hoc signing of the unsigned macOS framework also verifies deep and strict, and the app seals it by cdhash, as with the rcodesign build. The identity framework fails only on trust.

## 4. Gaps

| Gap | Row |
|---|---|
| Apple's view of an identity signature (needs a chain Apple trusts) | 8.INIX-143 |
| Device or simulator install | 8.INIX-041 |
| Notarisation | 8.INIX-042 |
| watchOS and visionOS distribution profiles | 8.INIX-044 |
| Real Apple chain, timestamp and Apple-issued profiles | 8.INIX-143 |
| restrict and linker-signed flags | 3.INIX-221 |
