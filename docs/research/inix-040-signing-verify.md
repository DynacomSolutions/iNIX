# INIX-040: signing and nested-bundle verification across targets

Row 8.INIX-040. Date 2026-10-18. x86-64 Linux, no Apple host. Verdict: **partial**. Five targets, signed ad hoc and with a throwaway development identity, verify on Linux and 183 tamper cases are each rejected for the expected reason. Nothing was checked by Apple's `codesign`, installed on a device or notarised; each of those is a gap with an owner row (section 6).

Files: `scripts/signing/suite.py` (suite and offline self-test), `scripts/signing/make_evidence_040.py` (evidence generator), results `docs/research/inix-040-results.json`, evidence `docs/research/evidence/inix-040-evidence.json` (evidence-v1, validated by `go test ./schemas`). Runner cells: `signing-suite-selftest` (offline) and `signing-suite-run` (toolchain; needs `INIX_SIGNING_LABS`, `INIX_RCODESIGN`, `openssl`).

## 1. What is built on what exists

| Piece | From | Used for |
|---|---|---|
| `adhoc.py` | 3.INIX-121, 3.INIX-167 | CodeDirectory page hashes per slice, Info and Resources slots, sealed resources, unsealed files, nested cdhash seals. One parameter added here (`want_adhoc`) so the same checks accept an identity-signed bundle and reject an ad hoc one. |
| `fake_apple.py` | 2.INIX-112, 8.INIX-039 | Throwaway root, WWDR-style intermediate and an "Apple Development" leaf. No real Apple identity or consumer app material is read. |
| `suite.py` (new) | this row | Signs each lab bundle nested-first with `rcodesign`, then verifies every Mach-O slice and applies the tamper table. |

Inputs are the unsigned (or linker-signed) lab bundles of 6.INIX-030 (iOS with six extensions), 6.INIX-031 (tvOS with Top Shelf), 6.INIX-032 (macOS with XPC service, login item, plug-in and bare helper, universal), 7.INIX-035 (watchOS companion with watch app and complication) and 7.INIX-037 (visionOS). The suite copies them first. The iOS and visionOS copies get a synthetic `Frameworks/Lab.framework` (a copy of the main executable with an `Info.plist`), because no lab embeds a framework; the macOS lab has none either and versioned frameworks are a gap.

## 2. What is verified

Per Mach-O slice of every nested item and the root:

- CodeDirectory page hashes equal the slice bytes, the Info and Resources special slots equal `Info.plist` and `CodeResources` (adhoc.py).
- Sealed resources, files not sealed, nested bundles and helpers sealed by cdhash (adhoc.py).
- Exact CodeDirectory flag set: `RUNTIME` on every macOS item, no `RUNTIME` on the iOS family (Swift Build never sets it there), `ADHOC` only for the ad hoc signer. Anything else, including `LINKER_SIGNED`, is rejected.
- Entitlements: the XML blob (slot 5) and the DER blob (slot 7) hash to the CodeDirectory slot digests and both parse to exactly the dictionary the suite signed with (sandbox keys on macOS, app group plus profile-style keys for an identity on the iOS family). Frameworks and plug-in bundles must carry none. The RequirementSet blob must match its slot digest.
- Identity only: the CMS signature verifies over the CodeDirectory with `openssl cms` against the throwaway root, and `rcodesign verify` must agree.

## 3. Results

| Target | Items signed | Slices | Tamper cases (ad hoc / identity) |
|---|---|---|---|
| iOS | app, 6 extensions, 1 framework | 8 | 17 / 20 |
| tvOS | app, Top Shelf extension | 2 | 13 / 16 |
| macOS | app, XPC service, login item, plug-in, bare helper | 10 (universal) | 24 / 27 |
| watchOS | companion app, watch app, complication | 3 | 17 / 20 |
| visionOS | app, 1 framework | 2 | 13 / 16 |

Tamper classes (each applied to a fresh copy, each must be rejected, the rejection text must match the class): main executable byte; `Info.plist` edit; `CodeResources` edit; sealed resource edit; unsealed file added; entitlements XML blob byte; entitlements DER blob byte; hardened-runtime flag toggled in the CodeDirectory; signer downgrade (identity bundle re-signed ad hoc) and upgrade (ad hoc bundle re-signed with an identity); for each nested kind present (extension, XPC service, login item or watch app, plug-in bundle, framework, bare helper): executable byte, `Info.plist` edit, removal, re-signing with other flags. Identity only: CMS signature byte, nested item re-signed with a second throwaway identity, verification against a different root. The CMS byte flip is also rejected by `rcodesign verify` on every target (second implementation agrees).

Observed behaviour worth knowing:

- macOS: nested bundles and the helper are sealed by cdhash in `CodeResources`; a consistently re-signed nested item is valid alone and is rejected by the outer seal.
- iOS family (iOS, tvOS, watchOS, visionOS): rcodesign 0.29.0 seals nested bundle contents file by file (`hash2`), not by cdhash, so nested tampering is rejected as `sealed file changed` or `sealed file missing`. Each nested item's own signature is still checked by the suite. Whether Apple's tool seals them the same way is open (8.INIX-253).
- Hardened-runtime flag tampering on an ad hoc bundle is only caught by the flag policy, because an ad hoc CodeDirectory is self-consistent and nothing signs it. For an identity bundle the CMS signature rejects it first.
- Entitlement blobs sit after `code_limit`, so page hashes do not cover them; the slot digest check is what rejects an edited blob.
- `fake_apple.export_p12` bundles the intermediate into the PKCS#12 file. rcodesign 0.29.0 then signs with the first certificate in the file (the intermediate), which gives a CMS signature that fails both `openssl cms` and `rcodesign verify`. The suite exports the leaf only and passes the intermediate through `--certificate-der-file`; that signs correctly. `--timestamp-url none` is required, otherwise rcodesign contacts Apple's timestamp service.

## 4. Tool per target

| Target | Signer | Verifier | Why |
|---|---|---|---|
| iOS, tvOS, watchOS, visionOS | rcodesign 0.29.0 (`rcodesign sign`, shallow per path, nested first) | `adhoc.py`, `rcodesign print-signature-info`, `openssl cms` and `rcodesign verify` for identities | Only tool installed that signs and inspects all five targets on Linux. The `codesign` stand-in of 3.INIX-166/187/188 wraps the same backend, so signing through it adds nothing to verification. |
| macOS | rcodesign 0.29.0, hardened runtime via `--code-signature-flags runtime`, entitlements per path | same | Same; per-path signing is needed because rcodesign applies flags and entitlements to the top bundle only. |

Alternatives, compared where cheap:

- `xtool` 1.22.2: help lists `setup auth sdk new dev ds devices install uninstall launch`; no signing or verification command. It signs inside `xtool dev` with Apple Developer Services credentials, so it cannot sign with a throwaway identity offline. Not used.
- `openssl cms`: independent CMS implementation; agrees with `rcodesign verify` on the control (accept) and on the CMS tamper (reject) for all five targets.
- `rcodesign verify` alone: its own output says it is known to be buggy and verifies little; it is a cross-check, not the verifier. On an ad hoc signature it fails with a CMS error, so it is used for identities only.
- `ldid`, `zsign`, `isign`: not installed; not evaluated.
- Apple `codesign --verify`: not available on Linux; gap 8.INIX-253.

## 5. Offline self-test

`python3 -I scripts/signing/suite.py --self-test` needs no rcodesign, SDK or `.data` file. It parses canned `print-signature-info` text and checks the flag, entitlement-digest, absent-blob and ad hoc policy rejections; byte-poke helpers; nested-first signing order and signing arguments on a synthetic macOS tree; the tamper table per signer; and the committed results file (every target and signer controlled, every class rejected, CMS cross-check agreement, every gap owned by a row in `TASKS.md`). The mechanics of `adhoc.py` are still covered by `signing-adhoc-selftest`.

## 6. Gaps

| Gap | Owner |
|---|---|
| Apple `codesign --verify --deep --strict` and `spctl`; Apple's seal style for iOS-family nested bundles | 8.INIX-253 |
| macOS frameworks with `Versions/A` symlinks (no fixture, `adhoc.py` does not follow them) | 8.INIX-254 |
| `embedded.mobileprovision` sealed into signed iOS-family bundles; signed entitlements against the profile | 8.INIX-255 |
| Device or simulator install acceptance | 8.INIX-041 |
| Notarisation, stapling, Gatekeeper | 8.INIX-042 |
| watchOS and visionOS profiles and distribution | 8.INIX-044 |
| Real Apple chain, trusted timestamp, real profile (the CMS check uses a throwaway root and no timestamp) | 8.INIX-143 |

Also not covered: SHA-1 CodeDirectories, the legacy `files` table, DER requirement slots, and the synthetic framework is a copy of an executable, not a built dylib.

## 6a. Restrict, linker-signed and constraints (3.INIX-298)

Every target is signed a third time as `adhoc-restricted`: each item goes through the codesign stand-in (`scripts/swiftbuild/standins/codesign.py`, 3.INIX-221 and 3.INIX-222) as `-s - -o [runtime,]restrict,linker-signed`, and the root also gets `--launch-constraint-self` and `--library-constraint` (DER slots 8 and 11). A versioned macOS framework is signed at `Versions/A` with rcodesign plus `cdflags.py`, because the stand-in finds no `Info.plist` there. Per slice the suite requires exactly the flag set ADHOC, RESTRICT, LINKER_SIGNED (plus RUNTIME on macOS) and exactly the constraint slots expected, each matching its CodeDirectory slot digest. Four extra tamper classes are rejected on every target: `restrict-flag`, `linker-signed-flag` (the bit cleared in the CodeDirectory) and `launch-constraint-self`, `library-constraint` (the DER blob flipped). The generic classes run on these bundles too. Apple's codesign accepts these bundles: run 39664884621 (workflow `codesign verify`, scope `restricted-inix-298`, `mac-vm-apple`, macOS 26.0 build 25A354, Xcode 26.0), log `docs/research/inix-298-codesign-restricted.log`. All 48 steps exit 0: `codesign --verify --deep --strict -vvv` on each root and `codesign --verify --strict -vvv` per item print `valid on disk` and `satisfies its Designated Requirement`. `codesign -d -vvv` prints `flags=0x20802(adhoc,restrict,linker-signed)` on 15 iOS-family items and `flags=0x30802(adhoc,restrict,runtime,linker-signed)` on the 6 macOS items. The five roots print `Launch Constraints: Has Self Launch Constraints` and `Library Load Constraints: Has Library Load Constraints`; Apple's `-d` shows that the slots exist, not their contents. The contents of these constraints are checked against Apple's validator by the stand-in (3.INIX-300, `docs/research/inix-300-constraint-schema.md`; the suite's own plists were already valid, and its evidence file was not regenerated). Left: amfid or device acceptance at run time (8.INIX-041). Identity signing is not combined with the two bits: they are written after rcodesign, which is only safe without a CMS signature.

## 7. Reproduce

```
python3 -I scripts/signing/suite.py --self-test
python3 -I scripts/signing/suite.py run --rcodesign <rcodesign> --labs <dir with ios tvos macos watchos visionos> --work <empty dir> --out results.json
python3 -I scripts/signing/make_evidence_040.py --rcodesign <rcodesign> --labs <dir> --work <empty dir>
```
