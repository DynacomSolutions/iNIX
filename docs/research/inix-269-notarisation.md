# INIX-269: real notarisation of the macOS lab app

Row 8.INIX-269. Date 2026-10-18. Verdict: **done for the Linux route**. A Developer ID Application signed macOS app, its zip and its pure HFS+ dmg were accepted by Apple's notary service, and tickets were stapled to the dmg and the app, all from Linux with rcodesign 0.29.0. Gatekeeper and Apple tooling on a Mac remain open (8.INIX-270, 8.INIX-271). Results: `docs/research/inix-269-results.json`. No submission or request IDs are recorded.

Scripts: `scripts/asc-upload/owner_devid.py` and `scripts/asc-upload/owner_notarise.py` (offline self-tests in `asc-upload-selftest`). Both ran with the owner's approval, outside the agent.

## What happened

| Step | Result |
|---|---|
| `owner_devid.py` preflight (`GET /v1/certificates`, type DEVELOPER_ID_APPLICATION) | Dynacom admin key sees 1 existing certificate |
| `owner_devid.py` create certificate | HTTP 403: only the Account Holder can do this. It failed with the consumer app key and with the Dynacom admin key. **No App Store Connect API key can create a Developer ID certificate here**; the script cannot do its main job on this team. |
| Identity used | The team's existing Developer ID Application p12 (shared with other projects), copied by the owner's driver into `DYNACOM_APPLE_DEVELOPER_ID_P12_BASE64` and `_P12_PASSWORD` |
| Sign app | `rcodesign sign --for-notarization`, hardened runtime on every slice, entitlements, Apple's timestamp server; a CMS timestamp token is present |
| Sign dmg | ok |
| `notary-submit --wait` zip | Accepted, "Ready for distribution", no issues |
| `notary-submit --wait --staple` dmg | Accepted, "Ready for distribution", no issues; a 1863-byte ticket stapled to the dmg |
| `rcodesign staple` on the app | Ticket found by code directory hash and written to `Contents/CodeResources` |

## Findings

- The shared p12 means the signature carries that team's real identity; the artefacts are throwaway and unpublished.
- The API route for creating a Developer ID certificate needs the Account Holder; an admin key is refused. Creating one needs the Account Holder in the developer portal (the CSR is made on Linux).
- `rcodesign notary-submit` accepts a zip and a dmg directly; a zip cannot be stapled, so the app is stapled afterwards from the zip submission's ticket.
- The pkg was not submitted: it needs a Developer ID Installer certificate.

## Left open

| Item | Row |
|---|---|
| `codesign --verify --deep --strict`, `spctl --assess`, `hdiutil verify` and `attach`, first launch on a Mac | 8.INIX-270 |
| `stapler validate` on the stapled app and dmg; whether `adhoc.py` must exempt `Contents/CodeResources`; pkg | 8.INIX-271 |
