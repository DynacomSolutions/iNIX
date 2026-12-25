# INIX-042: macOS direct distribution (Linux part)

Row 8.INIX-042. Date 2026-10-18. Verdict: **partial**. A Developer ID style signed macOS app is packaged as zip, dmg and pkg on Linux and re-verified; the notarisation request is built, but nothing was submitted to Apple. Gatekeeper, real notarisation and real stapling are gaps with owner rows (section 5).

Files: `scripts/macos-dist/run.py` (run and offline self-test), results `docs/research/inix-042-results.json`. Runner cells `macos-dist-selftest` (offline) and `macos-dist-run` (toolchain; needs `INIX_SIGNING_LABS`, `INIX_RCODESIGN`, `INIX_DOWNLOADS`, the `hfsdmg-run` work directory, `openssl`, `unshare`, `unzip`).

## 1. Hard limits observed

No Apple endpoint was contacted and no real credential was read. Signing uses `--timestamp-url none`. The throwaway API key for `notary-submit` is generated per run. `notary-submit` and `staple` run under `unshare -rn` (empty network namespace); the script refuses to run them if `unshare` fails.

## 2. What was built and checked

| Step | How | Result |
|---|---|---|
| Identity | `fake_apple.py` throwaway CA; leaf extensions 1.2.840.113635.100.6.1.13 (Developer ID Application) and .14 (Installer) | `rcodesign analyze-certificate` profiles them `DeveloperIdApplication` and `DeveloperIdInstaller`. The intermediate is still the WWDR-style one, not Apple's Developer ID CA. |
| Sign app | `suite.sign_tree` (PR #177): nested items first, `--code-signature-flags runtime`, sandbox entitlements, identity signer | `suite.verify_app`: 5 items, 10 slices, CodeDirectory flags, XML and DER entitlements, CMS against the throwaway root, `rcodesign verify`. |
| zip | Python writer in `ditto -c -k --keepParent` shape: `.app` top entry, Unix modes in `external_attr`, symlinks as links | `unzip -t` clean; extracted tree digest equals the signed tree; extracted app verifies. |
| pkg | `scripts/bundle` `make_macos_pkg` (INIX-124), then `rcodesign sign` on the xar with the Installer identity | `scripts/bundle/check.py` accepts the unsigned pkg; `print-signature-info` shows the Developer ID Installer chain. |
| dmg | INIX-136 tools (`newfs_hfs`, `hfsplus addall`, `dmg build`), `rcodesign sign` on the UDIF with the Application identity | `check.py` and `7zz t` accept it; `7zz x` gives a tree identical to the signed app (modes and links included). |
| Notary request | POST body `{submissionName, sha256}` for `https://appstoreconnect.apple.com/notary/v2/submissions`, built from the zip | Constructed only. `rcodesign notary-submit` hashes the zip, then fails at the request with "error sending request" (empty namespace). |
| Staple | `rcodesign staple` under the empty namespace; fixture ticket placed at `Contents/CodeResources` | `staple` computes the cdhash and tries `api.apple-cloudkit.com` ticket-delivery lookup, so it cannot staple offline. The fixture leaves the signature files byte-identical. |

## 3. Findings

- `hfsplus addall` stores every file as mode 0644. A hardened-runtime executable would lose its execute bit; the script restores 0755 with `hfsplus chmod`. Apple tooling has not seen the result (8.INIX-270).
- `adhoc.py`, the INIX verifier, rejects the fixture ticket as "files not sealed by CodeResources: ['CodeResources']". Whether Apple's `codesign --verify` accepts a stapled app, and so whether the verifier must exempt it, is open (8.INIX-271).
- rcodesign signs `.pkg` (XAR) and `.dmg` directly; there is no `productsign`. The signature checked here is rcodesign's own printout, not `pkgutil --check-signature`.
- "Secure timestamp" is only a flag shape: Apple's requirement is a trusted timestamp from Apple's TSA, which is rcodesign's default when `--timestamp-url none` is omitted.

## 4. Offline self-test

`python3 -I scripts/macos-dist/run.py --self-test` needs no rcodesign or `.data` file: zip modes and symlinks, `unzip` round trip, request body shape, ticket placement, gap rows in `TASKS.md`, and the committed results file.

## 5. Gaps

| Gap | Owner |
|---|---|
| Real notary submission with an owner-approved account, real Developer ID certificates, trusted timestamp | 8.INIX-269 |
| `codesign --verify`, `spctl --assess`, `pkgutil --check-signature`, `hdiutil`, first launch on a Mac | 8.INIX-270 |
| Real ticket, stapling dmg and pkg, `stapler validate`, verifier treatment of `Contents/CodeResources` | 8.INIX-271 |

Not done: the optional ad hoc `spctl` control on the `mac-vm-apple` runner (no workflow added).
