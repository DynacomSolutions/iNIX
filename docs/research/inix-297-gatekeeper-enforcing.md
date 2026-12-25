# INIX-297: the notarised macOS lab app with Gatekeeper enforcing

Row 8.INIX-297. Date 2026-10-29. Verdict: **done**. A Linux-built macOS lab app (deployment target 26.0, notarised by Apple) passes `codesign --verify --strict`, `spctl`, `stapler validate` and launches under enforcing Gatekeeper on both Mac runners (Xcode 26.0 and Xcode 27.0 images, both macOS 26.5 build 25F71, arm64). Workflow runs 40748082293 (`runner=xcode27`) and 40748077269 (`runner=xcode26`), plus earlier runs 40733814585, 40736633218, 40742067624, 40742073686, 40743648797, 40743654164 and 40745054768 that built the script up. Artefacts were carried on a temporary branch, now deleted.

## What was wrong in 8.INIX-270

| Problem | Cause | Fix |
|---|---|---|
| dyld abort on macOS 26.0 | lab built with deployment target 27.0 and `DiskImageKit` linked strongly | build with `INIX_DEPLOYMENT_TARGET=26.0` (the lab already guards the 27 API with `#available`); `swbuild_pif.py` now links `DiskImageKit` with `-weak_framework` below 27.0 |
| `assessments disabled` | an older VM image | both current runner images report `assessments enabled` before any change, and `sudo spctl --global-enable` is a no-op that exits 0; no cluster change is needed |
| notary: "The signature of the binary is invalid" | `owner_notarise.py` signed the app root with `--exclude '**'` after its nested items; the 26.0-target main binary then failed Apple's check. One-shot signing and per-item signing with the root signed without `--exclude` were both Accepted; the exact rule behind it is not understood | the root is signed without `--exclude` |

The SDK field of `LC_BUILD_VERSION` needs Swift Build patch 0011 (3.INIX-397): the build used the patched `swbuild` in `toolchains/swift-build-patched` (minos 26.0, sdk 27.0, `verify.py` passes, ALL OK).

## Results (both runners, same values)

| Check | Result |
|---|---|
| `spctl --status` | `assessments enabled` before and after `enforce.sh` (passwordless sudo available, `spctl --global-enable` exit 0) |
| `codesign --verify --deep --strict` on the app, and on the copy inside the mounted dmg | valid on disk, satisfies its Designated Requirement |
| `xcrun stapler validate` app and dmg | "The validate action worked!" |
| `spctl --assess --type execute -vv`, quarantined app, unpacked zip (no ticket stapled), quarantined copy from the dmg | accepted, source Notarized Developer ID, origin Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001), no `override=` line |
| `spctl --assess --type open --context context:primary-signature` dmg | accepted, Notarized Developer ID |
| `hdiutil verify` | VALID |
| launch from the mounted dmg, alive after 3 s | ALIVE (also `DiskImageKit` absent from macOS 26.5 is no longer fatal) |
| quarantine-flagged launch with `open` (LaunchServices) | ALIVE after 3 s, run from a randomised `AppTranslocation` path (Gatekeeper path randomisation); `pre-translocationBundlePath` is the quarantined copy; syspolicyd logs `Prompt shown ... waiting for response`, and the process starts once the prompt is answered (System Events click, or the quarantine flag with the user-approved bit 0x40) |
| quarantined executable started from a shell | ALIVE |
| contrast: the same app signed with the same Developer ID but not notarised, quarantined | `spctl` **rejected**, source Unnotarized Developer ID (exit 3) |

Enforcement is therefore shown by the rejection of the unnotarised copy, the first-launch prompt, translocation and the absence of `override=security disabled`.

## Tools

`gatekeeper.yml` has `runner` (xcode26, or the fixed-`runs-on` `gatekeeper-xcode27` twin), `enforce` and `probe` inputs; `scripts/gatekeeper/enforce.sh` prints the state and tries `sudo -n spctl --global-enable` (changes only the ephemeral job VM, never the cluster). `vm_check.sh` takes the artefacts from `gk-artefacts/` and, when present, `MacLab-unnotarised.app.tgz` for the contrast.

## Gaps

- Only arm64 VMs; the x86_64 slice was signed and notarised but never run.
- The first-launch prompt was answered with a System Events click that the VM allows; a real user dialog was not seen on a screen.
- Gatekeeper behaviour on a real macOS 27 host is unproven: both runner images are macOS 26.5 (the lab runs there through the lower deployment target and the weak `DiskImageKit` link).
- The `--exclude` finding was found by trying variants, not explained.
