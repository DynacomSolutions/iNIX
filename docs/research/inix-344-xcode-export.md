# 4.INIX-344: Xcode archive and export of dev.inix.throwaway without a signing identity

Owner decision: no key, certificate or profile reaches the runner. Run 39919335560 (`mac-vm-apple`, Xcode 26.0), scope `export-inix-344` of `xcode-bundles-oracle.yml`, script `scripts/bundle/vm_export_344.sh`.

## What ran
`xcodebuild archive` of the generated `Throwaway` project (bundle `dev.inix.throwaway`, iOS, Release) with `DEVELOPMENT_TEAM=EXAMPLE001` (the Dynacom team ID, not a secret), `CODE_SIGNING_ALLOWED=NO`, `CODE_SIGN_IDENTITY=""`. The archive succeeded, but its `Info.plist` has `Team = ""` and `SigningIdentity = ""`: an unsigned archive records no team, whatever DEVELOPMENT_TEAM says.

## `-exportArchive` refusals (method app-store-connect, rc=70 each)
| Options | Exact error |
| --- | --- |
| manual, no teamID | `exportArchive No Team Found in Archive` |
| manual, teamID set, empty signingCertificate | `exportArchive No signing certificate "iOS Distribution" found` |
| automatic, teamID set | `exportArchive No profiles for 'dev.inix.throwaway' were found` |

Cause: export re-signs, so it needs the team in the archive (only a signed archive has it), then a distribution certificate with its private key and a matching profile. All three are absent on the runner by decision. No IPA can come from this route; an Xcode-exported IPA needs a signed archive on a machine that holds the identity (open item for the owner).

## Roundtrip against the Linux assembler
App taken from `Products/Applications/Throwaway.app` of the archive and fed to `python3 -I scripts/bundle/oracle.py roundtrip`:

    ok   Throwaway.app (iphoneos): 3 paths equal=True, Info.plist equal=True, executable bytes equal=True, ipa members equal=n/a, checker 17/17
    0 mismatches

`_CodeSignature` and `embedded.mobileprovision` are ignored by the oracle (`IGNORE_DIFF`).

## Remaining member differences
- `_CodeSignature/CodeResources`, the code signature in the executable and `embedded.mobileprovision`: absent from the Xcode archive (unsigned), present in a signed IPA from the Linux signer. Cause: no identity, by decision.
- `Payload/Throwaway.app/...` member list of an Xcode-exported IPA: not compared (`ipa members equal=n/a`), because no export succeeded. `SwiftSupport/`, `Symbols/` and similar IPA-level folders that `-exportArchive` adds are therefore unverified.
- Linux-built signed IPA from 8.INIX-220 is no longer on disk; the roundtrip uses the assembler on the Xcode bundle instead.
