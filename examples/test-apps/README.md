# Test apps

Small apps to test an iNIX build on real Apple hardware. One Xcode project, `TestApps.xcodeproj`, holds all of them. The watch, TV and Vision apps show their checks on the screen, and a check turns green when you do it.

| Scheme | Runs on | What to check |
| --- | --- | --- |
| `DesktopTest` | Mac with Apple silicon, macOS 14 or later | Window, buttons, slider, text field, menu bar, icon, a SwiftUI window, Gatekeeper |
| `WatchTest` | Apple Watch, watchOS 10 or later, no iPhone app | Touch, haptic, Digital Crown |
| `TVTest` | Apple TV, tvOS 17 or later | Focus, select, play/pause |
| `VisionTest` | Apple Vision Pro, visionOS 2 or later | Look and pinch, 3D content, an immersive space |

## Build on Linux

Use the `setup` action with `components: swift xcodeproj` (see [`docs/consumer-ci.md`](../../docs/consumer-ci.md)). Then:

```sh
inix-xcodebuild -project examples/test-apps/TestApps.xcodeproj -scheme DesktopTest -configuration Release \
  -destination generic/platform=macOS -derivedDataPath build CODE_SIGNING_ALLOWED=NO build
```

`CODE_SIGNING_ALLOWED=NO` leaves the signature to the release step. Without it, the build signs the app ad hoc and adds the entitlement `application-identifier`. The release signature keeps that entitlement, and macOS does not start an app that has it without a provisioning profile.

`inix-xcodebuild` takes only iOS and macOS. For the other three apps, use the generic recipe that `inix build` uses, `scripts/xcodeproj-ingest/build_project.py`:

| Scheme | Arguments |
| --- | --- |
| `TVTest` | `--platform tvos` |
| `VisionTest` | `--platform visionos` |
| `WatchTest` | `--platform watchos --setting CODE_SIGNING_ALLOWED=NO --launch-check off` |

A watch app stays unsigned on Linux, because a real watch needs your certificate and profile. The static launch check does not read 32-bit watch apps yet.

## Release the desktop app

The workflow `apple-distribute-check.yml` signs `DesktopTest` with a Developer ID, notarises the app and staples its ticket. Then it does the same for the disk image that holds the app. Each step is a command of `scripts/distribute/dist.py`. The release never runs by itself. A person starts it:

```sh
gh workflow run apple-distribute-check.yml --repo DynacomSolutions/iNIX -f mode=real
```

The job `desktop-pkg` prints two files in its log as base64 text, because `gh run download` does not find the artefacts of these runners:

- `DesktopTest.dmg`: the disk image with the app. Both are signed, notarised and stapled.
- `DesktopTest.pkg`: installs the same app in `/Applications`. The package itself is not signed, because that needs a Developer ID Installer certificate. With one, give it to [`package-macos.py`](package-macos.py).

With `mode=dry-run`, the workflow signs with a throwaway identity and sends nothing to Apple. A Mac refuses that app.

## Test the desktop app on a Mac

Wait until the workflow run is complete. Then read both files from its log. Use the identifier of the run for `RUN_ID`:

```sh
mkdir -p ~/Downloads/desktop-test
cd ~/Downloads/desktop-test
gh run view RUN_ID --repo DynacomSolutions/iNIX --log > run.log
for f in DesktopTest.dmg DesktopTest.pkg; do
  LC_ALL=C sed -n "/Z BEGIN $f\$/,/Z END $f\$/p" run.log | sed '1d;$d;s/.* //' | base64 --decode > $f
done
```

Check the disk image. The first command marks it as a browser marks a download, so that Gatekeeper checks the app at its first start. `stapler` comes with Xcode.

```sh
xattr -w com.apple.quarantine "0081;$(printf %x "$(date +%s)");Safari;$(uuidgen)" DesktopTest.dmg
spctl -a -vvv -t open --context context:primary-signature DesktopTest.dmg
xcrun stapler validate DesktopTest.dmg
open DesktopTest.dmg
```

Drag the app to Applications in the window that opens. Then:

```sh
codesign --verify --deep --strict --verbose=2 /Applications/DesktopTest.app
spctl -a -vvv /Applications/DesktopTest.app
xcrun stapler validate /Applications/DesktopTest.app
open /Applications/DesktopTest.app
```

Good results:

- `spctl` prints `accepted` and `source=Notarized Developer ID`.
- `codesign` prints `valid on disk` and `satisfies its Designated Requirement`.
- `stapler` prints `The validate action worked!`.
- The window opens after one question about an app from the internet. The buttons, the slider, the name field, the switch and the Counter menu work. `DesktopTest` > Show Details shows the macOS version.

To test the package, delete the app from Applications first. The package installs it there again:

```sh
sudo installer -pkg DesktopTest.pkg -target /
```

## Test on a watch, a TV or a Vision Pro

1. Open `TestApps.xcodeproj` in Xcode 27.
2. Select the scheme and your device.
3. In Signing & Capabilities, select your team. If the bundle identifier is taken, change it.
4. Run the app, and do each check until it is green.

## Tests of the desktop app

- `macOS/Tests` holds unit tests with Swift Testing.
- `macOS/UITests` holds UI tests that run inside the app. They post real mouse events and check the controls. On a Mac, first allow the app in System Settings > Privacy & Security > Accessibility.
- On a Mac, `Product > Test` runs both. On Linux, `scripts/darwinuser/ws752/uitest734_linux.sh` runs the UI tests, and the consumer CI runs that script.
- `XCUIApplication` works only on a Mac. It needs Apple's `testmanagerd`.
