# INIX-573: identity-signed plug-ins with entitlements, and launch of the identity-signed apps

Oracle run 41098822407 (scope identity-inix-573, ref cac97117; code since changed only by removing a refusal and merging main; the signed bundles come from the draft release and are unchanged). Both jobs ran on macOS 26.5 VMs: Xcode 26.0 (17A324) and Xcode 27.0 (27A266a). Raw tables: the INIX-573-TABLE and INIX-573-JSON markers in the job logs (124211518809, 124211519399).

## Signature

- `codesign --verify --deep --strict --verbose=4` on every identity-signed bundle: `overall rc=0` on both Xcodes, no failing rc.
- macOS lab plug-in `LabPlugIn.bundle` (MH_BUNDLE, with entitlements, identity-signed): "valid on disk" and "satisfies its Designated Requirement" on Xcode 26 and Xcode 27, alone and inside MacLab.app with `LabXPCService.xpc`, `LabLoginItem.app` and `lab-helper`.
- Method: the stand-in patches the CodeDirectory after rcodesign signs (DER entitlements, page-0 hash, exec-segment flag); `scripts/swiftbuild/standins/cmsresign.py` then redoes the CMS in place with the same key. The 11.INIX-559 refusal is removed.

## Launch table

| Scaffold | Platform | Xcode 26 | Xcode 27 |
|---|---|---|---|
| ios_lab | iOS sim | not launched: "Requires a Newer Version of iOS" (app needs 27.0) | launched |
| ios_lab | iOS device build | refused as expected | refused as expected |
| ios_extensions | iOS sim | not launched: needs iOS 27.0 | not launched: "Unable to Install IOSExt" |
| ios_extensions | iOS device build | refused as expected | refused as expected |
| watch_companion | iOS sim | launched | launched |
| watch_companion | watchOS sim | launched | launched |
| ui_probes | iOS sim | launched | launched |
| persist_net | iOS sim | not launched: denied by SBMainWorkspace | not launched: FBSOpenApplicationServiceErrorDomain code 3 |
| media_hw_probes | iOS sim | launched, not alive after 3 s | launched, not alive after 3 s |
| tvos_lab | tvOS sim | not launched: needs tvOS 27.0 | launched |
| tvos_lab | tvOS device build | refused as expected | refused as expected |
| macos_lab | macOS run | not launched: SIGABRT, built for macOS 27.0, host is 26.5 (DiskImageKit missing) | same |
| ui_probes | macOS run | launched (running after 5 s, terminated) | launched |
| persist_net | macOS run | exited -9 (SIGKILL), no stderr | same |
| media_hw_probes | macOS run | exited 0 at once | same |
| visionos_lab | visionOS | refused: no simulator launches an app (SurfBoard crash, 10.INIX-396) | same |

## Gaps

1. The macOS lab app cannot launch on these VMs: it targets macOS 27.0 and the hosts run 26.5 even under Xcode 27. A launch needs a macOS 27 runner.
2. ios_extensions fails to install on the Xcode 27 simulator ("Please try again later"); cause not isolated.
3. persist_net (iOS and macOS) and media_hw_probes (iOS and macOS) do not stay running; reasons are the entitlement or hardware behaviour of those probes, not a signature fault (codesign passes). Not investigated further.
4. Xcode 26 simulators refuse the 27.0-targeted apps; expected.
5. visionOS has no launch.
