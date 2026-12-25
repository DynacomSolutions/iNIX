# 10.INIX-663: a CoreSimulatorService / simctl stand-in, with IOKit and IOSurface

Step 6 of the plan in `docs/research/inix-622-simulator-services.md`: the `xcrun simctl` operations iNIX's flows use, run on Linux
under dxrun, with the IOKit a simulator process talks to. The work is black-box: Apple's command-line tools are run on a Mac and their
output is captured, public headers and open-source xnu/IOKit sources give the message layouts, and dxrun traces show what the
simulator runtime's own libraries ask for. No Apple binary is disassembled, decompiled or patched.

## Pieces

| Piece | What it does |
|---|---|
| `scripts/darwinuser/oracle663.sh` | Mac capture, through workflow `xctest-oracle.yml` (runner `xcode27`). It runs every simctl step with its stdout, stderr and exit code kept apart, lists the device directory, and runs `fixtures/iosurf.c` in the simulator. |
| `docs/research/artifacts/inix-663/oracle-41581646533.txt` | The capture from run 41581646533 (macOS 26.5, Xcode 27, iOS 27.0 runtime). |
| `scripts/darwinuser/oracle663b.sh`, `docs/research/artifacts/inix-663/oracle-41586968148-appex-order.txt` | A second capture (run 41586968148) that installs the device-build app repeatedly and gives each reported extension a display name. It shows which extensions installd checks and in what order, and the platform error that comes next. |
| `scripts/darwinuser/simctl.py` | The stand-in, covering `list`, `create`, `boot`, `bootstatus`, `spawn`, `install`, `get_app_container`, `listapps`, `launch`, `terminate`, `uninstall`, `shutdown` and `delete`. Its text, exit codes and spawn environment are copied from the capture. |
| `scripts/darwinuser/coresim_errors.json`, `coresim_catalogue.json` | The Mac's error texts with their exit codes, and the device-type and runtime records taken from the capture. |
| `scripts/darwinuser/coresim663.sh` | The same steps, in the same order, run against `simctl.py` on Linux. |
| `scripts/darwinuser/coresim_eq.py` | Compares the two captures step by step after masking per-run values: UUIDs, PIDs, dates, launchd socket names, sizes on disk and host paths. |
| `scripts/darwinuser/dxrun/iokit.c` | The IOKit MIG subsystem 2800 and `host_get_io_main` (mach_host 205). It holds a small registry: the root, IOSurfaceRoot, the display (class AppleParavirtDisplay, an IOMobileFramebuffer) and IOPMrootDomain. Matching works on binary-serialised dictionaries (OSSerializeBinary, open source). |
| `scripts/darwinuser/dxrun/iosurface.c` | The IOSurfaceRoot user client. It answers every selector with `kIOReturnUnsupported`; see "Refused". |
| `scripts/darwinuser/dxrun/bsd.c` | `csops` 7 and 16: code-signing status and entitlements of a spawned process. The trace now names the peer of an AF_UNIX `connect`. |
| `scripts/darwinuser/dxrun/main.c` | `DXRUN_GUEST_ENV` keeps host-only variables (systemd's, `XDG_RUNTIME_DIR`, D-Bus) and every `DXRUN_*` out of the guest environment, so a spawned process sees the environment CoreSimulator gives it. |

A booted device is a `machbroker` in a bounded systemd user unit (`inix-sim-<UDID>`). Its socket is
`$XDG_RUNTIME_DIR/inix-sim/<UDID>.sock`, because a path under the device directory goes past the 108-byte `sun_path` limit. Each
spawned or launched process runs under dxrun in its own scope, bounded by `RuntimeMaxSec` and `timeout`, with `IOWeight=10`.

## Status against the oracle

`coresim_eq.py` on the Linux run gives the result below; the summary line is in the PR description.

| Area | Result |
|---|---|
| `list runtimes` / `list -j runtimes` | Exit code and stderr equal. Stdout is compared on exit code only, because it lists the host's runtimes. |
| `list devicetypes` (iPhone 17 Pro) and its JSON record | Equal. |
| `create` by identifier and by name; bad device type (146); bad runtime (145) | Equal. |
| `list devices` / `list -j devices`, shut down and booted | Equal, with sizes on disk and `lastUsedAt` masked. |
| `spawn` on a shut-down device (149); `spawn`, `spawn booted`, missing program (111), bad UDID (148) | Equal. The environment matches CoreSimulator's variable for variable; only the volatile values are masked. |
| `boot`; `boot` again (149) | Equal. |
| `install`, `install` again, device build with app extensions (1, installd's text), missing app (2) | Equal. installd asks for a display name only from share and notification-content extensions: Share first, then NotificationContent. After that comes the platform check (4, "Needs to Be Updated"); `simctl.py` reads the platform from the executable's `LC_BUILD_VERSION`. |
| `get_app_container` app, data, groups, missing (2); `listapps` record | Equal. |
| `launch` (pid line), `launch --console-pty`, missing (4); `terminate` not running (3), missing; IOSLab install, launch, terminate, uninstall | Equal. |
| `uninstall`, `uninstall` again; container after uninstall (2) | Equal. |
| `shutdown`, `shutdown` again (149); `install` and `launch` on a shut-down device (149) | Equal. |
| `delete`, `delete` again (148), `boot` on a deleted device (148); device directory removed | Equal. |
| `iosurf`: IOKit main port, root entry, root name, and the IOSurfaceRoot, IOCoreSurfaceRoot, IOMobileFramebuffer, AppleM2ScalerCSCDriver and IOPMrootDomain lookups with their classes | Equal (the first 8 lines of the step). |
| `iosurf`: everything from IOSurface property limits onwards | Refused; see below. |
| `bootstatus`, the device tree after `create`, the installed tree | Refused; see below. |

## Refused, and why

Each item below is refused because it can't be done within the task's rules (black-box only, no disassembly) or because it belongs to
another row.

- **IOSurface (surface creation, lock, lookup, use counts).** The simulator's `IOSurface.framework` reports "IOSurface not available" and
  returns NULL without sending a single IOKit message. The dxrun trace (`DXRUN_TRACE=1`) shows the fixture's own IOKit traffic first:
  `host_get_io_main` and the MIG 2877, 2827, 2810, 2880 and 2800 calls, all answered correctly. Next comes the framework's
  failure, and between the two there is no syscall, Mach trap or IOKit call except memory management. The only later traffic is
  logging: `connect` to `<device>/syslogsock`, then `/var/run/syslog`. IOSurfaceRoot is found in the registry, but nothing ever
  opens it. Whatever the framework checks is internal to it. Finding that check, or the IOSurfaceRootUserClient selectors and
  structures it would then use, means reading the framework's or the kernel extension's code. That is disassembly, so it is not done.
  The registry entries the fixture looks up match the Mac. The user client is present and answers `kIOReturnUnsupported`, so the
  failure is explicit.
- **`bootstatus` data-migration stages.** On the Mac these come from launchd_sim and the services it starts during boot. That is
  10.INIX-660 (`launchd_sim`, PR #691). The stand-in prints the terminal status line and "Device already booted, nothing to do."
  the same way the Mac does, but not the intermediate stages.
- **IOSLab's liveness check through `launchctl`.** It needs launchd_sim (10.INIX-660).
- **`XPC_FLAGS`.** A spawned process reports `XPC_FLAGS=0x2`, where the Mac reports `0x0`. Neither dxrun nor `simctl.py` sets it; it is
  set inside the guest's libxpc when there is no launchd_sim to check in with. The comparison masks the value; it should equal the
  Mac once 10.INIX-660 lands.
- **Device seed data at `create`.** CoreSimulator fills a new device's data directory from the runtime's seed content. That content is
  produced by Mac-only tools during first boot, and the capture shows only its file names. The device tree after `create` is therefore
  not compared; the directories `simctl.py` makes are the ones the Mac's spawn and launch paths need.
- **installd's metadata files.** These are `BundleMetadata.plist`, `SerializedPlaceholder.ipa` and the container-manager metadata. Their
  content is private and undocumented, so the installed tree is not compared. Bundle and data container locations, and every
  `get_app_container` and `listapps` answer, do match.
- **FrontBoard.** `launch` starts the app's executable directly with the environment FrontBoard gives it, and stands in for FrontBoard's
  check-in with a settle time (`INIX_SIM_LAUNCH_SETTLE`, default 20 s). An app that exits within that time reports the Mac's
  "exited" error (3).
- **The device's syslog, webinspector and testmanagerd sockets** are not served. Logging is 10.INIX-661 and testmanagerd is 10.INIX-662.
- **SimFramebuffer, SimulatorHID and the device type's `capabilities.plist`** are absent from the pinned roots, so the display and
  input services are not provided.
- **Device metrics** (screen size, scale, pitch, product class) are filled in for iPhone 17 Pro only, the one device type the oracle
  booted. The other 61 device types carry only their catalogue records.
- **`__CFPREFERENCES_AVOID_DAEMON=1`** is set in every guest process, because there is no cfprefsd (4.INIX-616). The comparison drops
  that one line.

## Overlap with other rows

`dxrun/bsd.c`'s `csops` 7 (code-signing status) and 16 (entitlements blob) are also needed by 10.INIX-661 and 10.INIX-662. Whichever
row merges second keeps one implementation.

## Reproduce

```sh
sh scripts/darwinuser/build.sh /var/tmp/inix-663/bin/dxrun
export DXRUN=/var/tmp/inix-663/bin/dxrun DXROOT=/var/tmp/inix-660/root MACHBROKER=/var/tmp/inix-663/bin/machbroker
timeout 1100 systemd-run --user --scope -q -p IOWeight=10 bash scripts/darwinuser/coresim663.sh > ours.txt 2>&1
python3 -I scripts/darwinuser/coresim_eq.py docs/research/artifacts/inix-663/oracle-41581646533.txt ours.txt
```

To renew the oracle, run workflow `xctest-oracle.yml` on runner `xcode27` with script `scripts/darwinuser/oracle663.sh`, then
copy the log from the first `=== INIX-663 HOST` marker onwards.
