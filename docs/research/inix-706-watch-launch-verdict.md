# 10.INIX-706: watch app launch on Linux — verdict

Question from the owner: can WatchLab (watchOS 27.0 simulator) launch on Linux under dxrun and match the Mac record
(run 41918693372: launch, alive 3 s, terminate)?

**Verdict: no black-box route is left under the current rules.** Every route ends at the same gap. A process must
answer as launchd does for a launchd job, and Apple publishes no interface for that reply.

Rules for this row: no disassembly, decompilation or byte-patching of Apple binaries, and no invented private launchd reply
formats. Apple's published open source may be read.

## The gap

WatchKit aborts with `Unexpected app type 0. Can't launch. currentBundleRecord: (null)`, because LaunchServices has no
record for the app. The record comes from `lsd`. Under dxrun, `lsd` never writes its first store. On the Mac
(oracles 42109098709, 42116990730, 42121059577), the first store comes after `installd`'s "rebuild built-in content
mapping". `installd` gets its staging root from `com.apple.MobileInstallationHelperService`, and under dxrun it logs
`Failed to setup remote proxy` (10.INIX-694, `inix-694-launchservices-registration.md`). On the Mac, `launchd_sim` starts
the helper as an `XPCService` job (`launchctl print`: `type = XPCService`).

## Routes tried

| # | Route | Where it stops | Black-box route left? |
|---|---|---|---|
| 1 | Start the helper as a plain job (no launchd) under the lshost stand-in, with `XPC_SERVICE_NAME` set, as 730/734 did for lsd, runningboardd, configd and diskarbitrationd | The helper's `xpc_main` asks launchd about its own job (routine `0x2ce`) and aborts with `An XPC service cannot be launched directly` (`artifacts/inix-694/helper-service-checkin.txt`). Empty and error replies both fail. A working reply holds launchd job state, which is a private format. | No |
| 2 | A stand-in for the helper written from published interfaces, as 734 wrote `notifyhost` from Apple's published `notify_ipc.defs` | Apple publishes no source, `.defs` or headers for MobileInstallation, `installd` or the helper service. The 734 route depended on Libnotify being open source. Here there is nothing published to build from. | No |
| 3 | Seed LaunchServices through lsd's own registration path (`lsregister`-style, as 670 did for Icon Composer on macOS) | The watchOS 27.0 runtime ships no `lsregister`: `usr/bin` has `lsdiagnose` and `pluginkit` only. The client path (`-[LSApplicationWorkspace registerApplication:]`, `fixtures/lsregister.m`) goes through `lsd`, which returns NO after about 10 min because its first store is not built. That store waits on `installd`'s rebuild, so this route needs route 1 or 2. | No (depends on 1/2) |
| 4 | The runtime's real `launchd_sim` (10.INIX-660), which would start the helper itself and also serve `launchctl list` for `lab-alive` | Run directly: `no child pid` (holding tank). Through `launchd_sim_trampoline`: the trampoline sends the host launchd's `com.apple.xpc.sim.launchd.rendezvous` message `0x2c3` and waits for the private reply (`artifacts/inix-694/trampoline-under-dxrun.txt`). | No |
| 5 | Apple's published launchd source (launchd-842) as a model | The published launchd predates the libxpc job protocol (routines `0x2ce`, `0x2c3`, the `?cpx` dictionaries). It does not describe these replies. | No |

Routes considered and not taken, because they break the rules or the goal:

- Copying a Mac-built `csstore` into the device. It is a Mac-produced artefact for each app and install path, so the lane
  would still depend on a Mac. It does not retire the Mac.
- Patching WatchKit's app-type check or the helper's launch check. Byte-patching is not allowed.

## What this means for the board

- The watchOS cells `launch-lab`, `lab-alive` and `terminate-lab` stay refused on Linux. The lane stays at 22 EQ, 3 refused
  (690/694).
- Rows that wait on watch launch (675 WatchConnectivity traffic; 725 WatchLab cells; the retained
  `codesign-verify-inix-178/179/435.yml` and the watch part of `runtime-sim.yml`) cannot become EQ by a black-box route.
  10.INIX-682 has to take them as Mac-only cells (the same class as 730's `open` launch and `lsappinfo`), or the rules
  have to change.
- A route opens again only if one of these becomes true: Apple publishes the libxpc/launchd job protocol or
  MobileInstallation sources; a future runtime ships `lsregister` or a public seeding tool; or a simulator runtime no longer
  needs the helper for the first store.

No code changed in this row. No new Mac oracle run was needed: the three 694 oracle runs already record the Mac side of each
stop point.
