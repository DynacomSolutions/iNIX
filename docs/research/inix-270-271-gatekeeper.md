# INIX-270 and INIX-271: Apple's tools on the notarised macOS lab artefacts

Rows 8.INIX-270 and 8.INIX-271. Date 2026-10-18. Verdict: **done, with gaps**. The Linux-built, Developer ID Application signed and notarised lab app, zip and dmg (8.INIX-269) are accepted by Apple's own tooling on a Mac. The first launch could not be proved on this VM, the pkg was not run and the VM does not enforce Gatekeeper. Results: `docs/research/inix-270-results.json`. No identifiers, secrets or paths are recorded.

Host: `mac-vm-apple`, macOS 26.0 (25A354), arm64, Xcode 26.0 (17A324). Workflow `.github/workflows/gatekeeper.yml` (`workflow_dispatch` only, no schedule) runs `scripts/gatekeeper/vm_check.sh` and prints between `=====INIX-270-RESULTS-BEGIN=====` and `END` markers, because artifacts do not register on that runner. The workflow is not on main, so the dispatch used a temporary carrier branch that replaced the existing manual `install-sim.yml` and carried the artefacts (8.INIX-041 pattern). Two runs, both successful. The carrier branch was deleted afterwards: `git ls-remote --heads` shows no `tmp-` branch and the branch API returns 404.

## Results

| Check | Result |
|---|---|
| `codesign --verify --deep --strict --verbose=2` on the stapled app | valid on disk, satisfies its Designated Requirement |
| `spctl --assess --type execute -vv` on the app, quarantine attribute set as a browser would | accepted, source Notarized Developer ID |
| the same on the app unpacked from the unstapled zip | accepted (online ticket lookup) |
| `spctl --assess --type open --context context:primary-signature -vv` on the dmg | accepted, source Notarized Developer ID |
| `xcrun stapler validate` on the app and on the dmg | "The validate action worked!" for both |
| `hdiutil verify` on the dmg | checksum VALID |
| `hdiutil attach -nobrowse -readonly` | mounts (Apple_HFSX); the app inside passes `codesign --verify --deep --strict` |
| first launch from the mounted dmg, alive after 3 seconds | **no**: dyld abort, see below |

## Findings

- **The pure HFS+ dmg and its 0755 fix-up work on Apple tooling.** It verifies, mounts read-only and the app inside keeps a valid signature.
- **8.INIX-271: `Contents/CodeResources` must be exempt.** The stapled ticket is a file the signature does not seal. Apple's `codesign --verify --deep --strict` and `spctl` accept it, `codesign -dvv` reports `Notarization Ticket=stapled`, but `scripts/signing/adhoc.py` rejected the bundle with `files not sealed by CodeResources`. `adhoc.py` now skips `CodeResources` at the bundle root of the macOS layout only. The self-test has a positive case (ticket accepted) and a negative case (`Resources/CodeResources` still rejected); with the exemption removed the self-test fails. `suite.py` and the macos-dist harness reach the file through `adhoc.verify`, so no other checker needed a change.
- **Launch failed for a reason unrelated to signing.** The lab app is built with minos 27.0 and links `DiskImageKit`, which does not exist on macOS 26.0; dyld aborts (exit 134). A macOS 27 host or a lower deployment target is needed (8.INIX-297).
- **The VM does not enforce Gatekeeper.** `spctl --status` reports `assessments disabled`, so each `spctl` result prints `override=security disabled`. The policy evaluation still names the source (Notarized Developer ID) and the ticket was fetched from Apple's service, but this is not proof of enforcement (8.INIX-297).

## Gaps

| Item | Row |
|---|---|
| pkg: no Developer ID Installer certificate in the secrets, and App Store Connect API keys cannot create Developer ID certificates (HTTP 403, Account Holder only). `pkgutil --check-signature`, `spctl --assess --type install` and the pkg ticket are untested. | 8.INIX-296 |
| launch on macOS 27 with Gatekeeper enforcing | 8.INIX-297 |
