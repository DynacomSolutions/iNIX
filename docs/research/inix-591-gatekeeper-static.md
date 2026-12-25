# INIX-591: Gatekeeper and notarisation inputs, checked on Linux

Row 10.INIX-591, part of the Mac retirement plan (9.INIX-583, `docs/research/inix-583-mac-retirement.md` on branch `inix-583`). Date 2026-10-31. No Mac run was dispatched and no Apple service was contacted. Result: **done, with gaps.** `scripts/gatekeeper/static_inputs.py` reads a built app, zip or dmg and checks everything Gatekeeper and the notary service consume that is in the bytes. It agrees with every committed Apple verdict that has bytes to read: 19 of 19 on main, and 209 of 209 with the 10.INIX-590 corpus (one is a reasoned refusal, which is the expected answer). The Mac verdicts of 8.INIX-269, 270, 297 and 523 have no bytes to read, so they are matched by rule only (gap 1). It replaces `spctl --assess` and `stapler validate` as a **verdict input**. It does not replace Gatekeeper's live decision.

## 0. Gaps first

| # | Gap | Why | Follow-up |
|---|---|---|---|
| 1 | The verdicts of 8.INIX-269 (notary), 8.INIX-270, 8.INIX-297 and 8.INIX-523 (`spctl`, `stapler`) are **not replayed on bytes**. Those MacLab apps were never committed and are not on disk. The rule is carried over: stapled Developer ID shapes pass (526 and the dmg here), and the no-ticket contrast of 270 and 297 is a `refuse`. | Rebuilding the app would give different bytes, and notarising a new one needs Apple. 10.INIX-526 used the same signing path and its bytes are committed. | none: the same shapes are covered by the 526 bytes |
| 2 | Gatekeeper's live decision is not reproduced: ticket revocation, Apple's online ticket lookup, the local policy database, XProtect, the first-launch prompt, translocation, AMFI at launch. | None of it is in the artefact. The check lists it under `not_read` in every report. | RUNTIME (9.INIX-594 owner decision); AMFI rules in 9.INIX-593 |
| 3 | A Developer ID app with **no stapled ticket** gets `refuse`, not a verdict. | Its offline inputs are identical whether Apple accepted it (8.INIX-270, unstapled zip, online lookup) or rejected it (8.INIX-297, unnotarised copy). Passing a notary log for the same bytes (`--notary-results`, the `owner_notarise.py` results file) turns it into `pass` or `fail`. | none: this is the honest answer |
| 4 | The 10.INIX-590 corpus (190 of the 209 verdicts) is not on main yet (PR #614, `origin/inix-590` at `46b432a6`). `oracle.py` reads it automatically when `docs/research/signing-corpus/` and `scripts/signing-corpus/` are present; on this branch the CI cell checks the 19 verdicts on main. One corpus input, `maclab-universal-unsealed`, had been frozen from an older `MacLab-macos-universal.zip` (3.INIX-571 replaced it on main), so its tree hash no longer matched and the cell failed on purpose. 10.INIX-590 re-froze it on main's zip and recaptured it on both Xcodes (run 41158163017, Apple's verdict unchanged). | 10.INIX-590 is still open. | none: the cell picks it up when 590 merges |
| 5 | The stapled ticket format has no public specification. It was read from Apple's own tickets (two app tickets and one dmg ticket): `s8ch` header, certificate list, `g8tk` body, ECDSA P-256 SHA-256 signature over everything before it. Any other layout is a `refuse`, never a pass. | Apple can change it. | none |
| 6 | Notary-only rules that need Apple's server (malware scan, the per-file code-signing checks of nested archives, a revoked certificate) are not checked. The offline subset is: hardened runtime, secure timestamp, Developer ID chain, no `get-task-allow`, SDK 10.9 or later, valid seal. | Server side | none |
| 7 | pkg installers are not read (no Developer ID Installer certificate exists, 8.INIX-296 was dropped). APFS dmgs and HFS+ files that use the extents overflow file or compression are refused by `dmg_read.py`. | Not built by iNIX | per demand |
| 8 | Profile-gated entitlements on a Developer ID app (for example iCloud) are refused, not judged: AMFI matches them against `embedded.provisionprofile` at launch. | No committed artefact has one | 9.INIX-593 |

## 1. What is checked

`static_inputs.py ARTEFACT [--notary-results FILE] [--json]` gives `pass` (exit 0), `fail` (exit 1) or `refuse` (exit 2), with the reason and a class per failure. Standard library and the `openssl` CLI only; no rcodesign, no network. Chains are judged at the secure timestamp (the ticket at its own time), so the answer does not change with the clock.

| Input | How | Fails when |
|---|---|---|
| Signature present, not ad hoc | every Mach-O slice of every code file, SuperBlob read in Python | unsigned, ad hoc, linker-signed |
| Developer ID chain | CMS signature over the CodeDirectory verified by `openssl cms` against the pinned Apple Root CA; leaf marker `1.2.840.113635.100.6.1.13`, intermediate marker `…6.2.6`; one team for all code | broken CMS, chain to another root (`CSSMERR_TP_NOT_TRUSTED`), missing markers, two teams |
| Secure timestamp | RFC 3161 token in the unsigned attributes: imprint equals the hash of the CMS signature, `openssl ts -verify` at its own time against the pinned root | missing (the notary service rejects this), wrong imprint, bad token signature |
| Hardened runtime | CodeDirectory flag `0x10000` on every slice | flag missing |
| Entitlements | embedded blob | `get-task-allow` set; profile-gated keys without a profile give `refuse` |
| Platform and SDK | `LC_BUILD_VERSION` or `LC_VERSION_MIN_MACOSX` | not macOS or Mac Catalyst; SDK older than 10.9 |
| Seal | `scripts/signing/adhoc.py verify` (page hashes, special slots, every sealed file, nested code, unsealed files), now able to run without rcodesign | Apple's reasons, by class: sealed resource, resource directory, Info.plist, code |
| Fat file | bytes outside the slices of a universal file must be zero | a non-zero byte in the fat header padding (Apple: "An internal error has occurred", found by the 590 corpus) |
| Bundle structure | `Contents/` layout, executable present and executable, no symlink that leaves the bundle, load paths that leave the bundle and the OS | any of these; unresolved non-weak load paths give `refuse` |
| Stapled ticket | `Contents/CodeResources` of an app, slot `0x10002` of a dmg: signature verified with the leaf key, leaf "Software Ticket Signing" chained to the pinned Apple Root CA - G3 at the ticket time, every cdhash of the signed code listed | bad signature, wrong chain, a cdhash missing (a ticket from another notarisation) |
| Notary log | optional: the `owner_notarise.py` results entry whose SHA-256 equals the artefact | status other than Accepted, or issues |
| dmg | koly trailer, page hashes of the image, the rep-specific slot (the trailer with the signature length zeroed; offset kept, measured on Apple's image), CMS, ticket, then the `.app` read out of the HFS+ volume by `dmg_read.py` (TN1150, no mount) and checked as above with the dmg's ticket | any of these |

The root certificates are the public Apple files with the SHA-256 pins already in `scripts/signing/real_apple.py`, kept as text in `scripts/gatekeeper/apple_roots.py` (the repository ignores `*.cer`). They were taken from the pinned rcodesign 0.29.0 binary in the downloads cache, matched against the pins, with no new download.

## 2. Agreement with Apple's verdicts

`scripts/gatekeeper/oracle.py` compares every committed verdict. Rule: spctl accepted means the check must pass; spctl rejected means fail with Apple's reason among the classes named (or a reasoned refusal); `stapler validate` worked means the ticket check passes.

| Source | Verdicts | Result |
|---|---|---|
| 10.INIX-526 `vm_check.sh` logs, Xcode 26.0, 27.0 and the repeat run: five Catalyst zips each (`spctl`, `stapler validate`), zip hash checked against the committed zip | 15 | 15 agree |
| Apple's notary service on the 10.INIX-526 submission: the stapled dmg and the unstapled zip, now committed under `docs/research/artifacts/inix-591/` with the log summary. The dmg passes on its ticket alone; the zip refuses without the log and passes with it | 4 | 3 agree, 1 refused as expected |
| 10.INIX-590 frozen corpus (`origin/inix-590` at `46b432a6`, runs 41100818061, 41116463649 and 41158163017): `spctl --assess --type execute` on 95 inputs, each on Xcode 26 and 27 (14 bases, 8 mutations, including the two Developer ID notarised Catalyst apps) | 190 | 190 agree |
| **Total** | **209** | **208 agree, 1 reasoned refusal, 0 disagree** |

The first corpus run found one real gap: `exe-code-byte` flips byte 0x80 of the Catalyst executable, which lies in the fat header's padding. No signature covers it, so the seal check passed, but Apple rejects the file. The fat-file rule closed it (8 disagreements to 0).

Classes in the corpus: CSSMERR_TP_NOT_TRUSTED 32 (chain), "a sealed resource is missing or invalid" 54, "invalid resource directory" 38, "invalid Info.plist" 18, "invalid signature" 18, "An internal error" 8, "code has no resources" 4, rejected (ad hoc, exit 3) 14, accepted 4.

## 3. Self-test (CI cell `gatekeeper-static-selftest`)

23 cases on the committed notarised app and dmg, each against the rule it breaks: ticket removed (refuse), ticket bit flipped, ticket of the other notarisation (cdhash not listed), timestamp token bit flipped, signer signature bit flipped, symlink out of the bundle, hardened-runtime flag cleared, executable bit dropped, fat padding bit flipped, notary log Accepted and Invalid for the same bytes, ad hoc and linker-signed apps, dmg data, ticket and trailer bits flipped, the unsigned 8.INIX-207 dmg, the HFS+ reader on that dmg, the 526 logs and the notary rows. With the fat-file rule or the cdhash-listed rule removed, the self-test fails.

The new Python reader in `adhoc.py` (`native_code_directory`, used when no rcodesign is given) gives the same report as the rcodesign path on all six committed macOS and Catalyst apps, in both ad hoc and identity modes (12 of 12).

## 4. Files

`scripts/gatekeeper/static_inputs.py`, `oracle.py`, `dmg_read.py`, `apple_roots.py`; `scripts/signing/adhoc.py` (`superblob`, `native_code_directory`, `rcodesign=None`); `docs/research/artifacts/inix-591/` (`CatalystLab-notarised.dmg`, `CatalystLab-notarised-unstapled.zip`, `notarise-results.json`); runner cells `gatekeeper-static-selftest` and `gatekeeper-static-oracle`.
