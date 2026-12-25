# INIX-435 and INIX-422: why visionOS apps do not launch on the VM, and the other simulator gaps

Rows 8.INIX-435 and 10.INIX-422. Date 2026-10-25. Host `mac-vm-apple`: `VirtualMac2,1`, macOS 26.5 (25F71), Xcode 26.0, visionOS 26.0 runtime. Simulators, not devices. Raw data: `docs/research/artifacts/inix-435-vm-diag.json`; harness `scripts/runner/vm_diag.py` (cell `vm-sim-diag`), `scripts/install/sim_pair.py --order-test`. Runs (three Mac dispatches): 40174838652 (runtime-sim, runner session), 40174840284 (`codesign-verify-inix-435.yml`), 40191601322 (runtime-sim with `aqua=true` and `wc_order=true`).

## 1. SurfBoard: the cause is the audio server, not the GPU

The first hypothesis of 10.INIX-396 (no GPU path for the visionOS shell) is wrong. The crash report of `backboardd` (the process SurfBoard depends on; `launchctl` in the guest lists `com.apple.backboardd` and `com.apple.SurfBoard` exiting with -6 and -9) is `EXC_CRASH` / `SIGABRT` with this stack:

```
abort
AudioToolboxCore  _ReportRPCTimeout(char const*, int)
AudioToolboxCore  _CheckRPCError(char const*, int, int)
libEmbeddedSystemAUs.dylib  AURemoteIO::Initialize()
AudioToolboxCore  AudioUnitInitialize
PHASE  Phase::Controller::SystemAudioIO::AudioIOUnit::Initialize()
PHASE  PHASEEngineImpl::ServerInit()
PHASE  -[PHASEEngine initWithUpdateMode:spatialMode:]
```

So `backboardd` starts the PHASE spatial audio engine, `AURemoteIO` waits for the audio server, the RPC times out, and the process aborts. SurfBoard then reports `The system shell (SurfBoard:<pid>) probably crashed` (`FBSOpenApplicationServiceErrorDomain` code 5) for every launch, Apple's Preferences included. This is the same abort as `mh-avfoundation` (`AURemoteIO::Initialize` after `_ReportRPCTimeout`), so 10.INIX-422 items (1) and (4) share one cause.

What the host looks like (run 40174838652):

- GPU: `AppleParavirtGPUIOGPUFamily` (`paravirtualizedgraphics,gpu`), working; `system_profiler SPDisplaysDataType` prints nothing. No crash frame is in Metal or a renderer.
- Audio: `system_profiler SPAudioDataType` lists `Apple Virtual Sound Device` as default input and output (2 channels, 48 kHz); `coreaudiod` runs; `/Library/Audio/Plug-Ins/HAL/ParrotAudioPlugin.driver` is installed. So a device exists, but the guest's audio RPC still times out.
- The runner process sits in the `Background` bootstrap session (`launchctl managername`), the console user is logged in. Hypothesis: the simulator's audio path needs the Aqua session. Tried in run 40191601322 (`sudo launchctl asuser <uid> sudo -u admin`, `managername` printed `Aqua`, CoreSimulatorService restarted): the same abort with the same frames, Preferences still `exit 5`. Not the session.
- Device types: the 26.0 runtime offers one (`Apple Vision Pro`; `simctl list devicetypes` also shows the 4K identifier, but it is the same type for this runtime), so no other type can be tried.
- `simctl boot` options are only `--arch`, `--disabledJob`, `--enabledJob` and `--checked-allocations`. The strings of `CoreSimulator` and `SurfBoard` hold no software-renderer or headless switch (empty lists in the data file). `simctl boot` is already headless (no Simulator.app, no window server use).
- Erase: tried again; boot 54 to 99 s, same crash.

Not tried (needs the next window): give the guest a working audio path. Candidates, in order: (a) `--disabledJob` for the guest job that starts PHASE or `audiomxd` consumers, found from `simctl spawn <udid> launchctl print system` (cheap, no host change); (b) a virtual loopback device on the host (BlackHole via `brew install --cask blackhole-2ch`, passwordless `sudo` exists on the VM), set as default output and input, then `sudo killall coreaudiod`; (c) ask the VM owner for the VM's virtio-sound device (`Apple Virtual Sound Device` may be present with no working stream). Nothing was installed on the host.

Verdict for 8.INIX-435 (2) and 10.INIX-422 (1): not a GPU or session limit; the guest audio server RPC times out on this VM. visionOS app launch stays blocked and `scripts/install/sim_watchvision.py` was rerun in run 40191601322 (watchOS-only app launched; visionOS install worked, launch `exit 5`, as before). The 10.INIX-396 visionOS app cells stay `blocked`.

## 2. WatchConnectivity queued transfers (8.INIX-435 (3), 7.INIX-178)

Xcode-built pair on the paired simulators (run 40174840284 and the order test in 40191601322):

- `sendMessage` and `updateApplicationContext` 6 of 6 each way; `transferUserInfo` and `transferFile` sent 6 each way, received 0.
- The sender-side daemon (`wcd`) completes the transfers: `handleUserInfoResult ... result: SUCCESS`, `... was a file transfer`, `handleFileResult`. The receiver's `wcd` runs `dequeueContentForClient:` when its app connects, and the app's `didReceiveUserInfo` and `didReceive file` never fire. At first connection `wcd` logs `not dequeueing content for client as it has no pairingID`, then `pairingIDs match. activating for currently active counterpart`.
- The paired watch lists the directly installed watch app (`enumerateLocallyAvailableApplications... remote app for bundle ID dev.inix.throwaway.watchkitapp`), so the missing companion push is not what blocks delivery.
- Activation order tested: send from the watch while the phone app is not running, launch the phone app 50 s later (and the reverse): the late receiver got `message` and `context` only (watch to phone: message 6, context 6; phone to watch: context 2), no userInfo, no file. Both apps foregrounded was the baseline. The `Aqua` session changes nothing.
- Apple's own documentation warns: "Always test Watch Connectivity file transfers on paired devices. The Simulator app doesn't support the `transferFile(_:metadata:)` method."

Verdict: a known simulator limit for `transferFile`, and by the same evidence for `transferUserInfo` (guaranteed-delivery queues need the IDS transport that the simulator does not provide). Not a missing step on our side. 7.INIX-436 keeps the device part.

## 3. `pn-urlsession` and `vs-storyboard` (10.INIX-422 (2))

- Host network works (`curl https://example.com` gives 200; `en0` reachable).
- Inside the watchOS and visionOS simulators `pn-network` answers at once with `POSIXErrorCode 50: Network is down`, so the guess is right: no network path inside those simulators. A paired watch with a booted iPhone, and the Aqua session, change nothing.
- `pn-urlsession` sets `waitsForConnectivity = true`, which waits for a path forever, so the hang follows from the missing path. It is not fixable on the host side here; the cause of the missing path in the guest was not found (the guest has no `curl` or `scutil` to look further: `simctl spawn` of host tools fails with `Invalid or missing Program/ProgramArguments`).
- `vs-storyboard` hangs with no output. The `sample` of the probe could not be taken (the process name matched `simctl`; fixed in `vm_diag.py` for a later run). Open.

Follow-up row proposed: probe fix (drop `waitsForConnectivity` in a second URLSession probe so the cell asserts `notConnectedToInternet`, rebuild the artefact, repin the hash) plus a `sample` of `vs-storyboard`. It needs a Mac run to validate, so it waits for the Mac window.

## 4. Not done

- 8.INIX-435 (1): device lists in Watch and Vision Pro profiles need device registration, which is not allowed. Left for the report.
- 10.INIX-422 (3): `system-stat` needs the 27.0 runtime and waits on 4.INIX-106.
- Audio fix for `mh-avfoundation` and the shell: see section 1, not tried on the VM because the third dispatch is used.

## 5. 10.INIX-466: audio and network path

Run 40248517446 (`runtime-sim.yml`, ref inix-466, `diag466=true`, `loopback466=true`; jobs `diag-466` and `runtime-sim` both green), 2026-10-26, macOS VM `mac-vm-apple`, Xcode 26.0. Tools: `scripts/runner/vm_466.py`, `scripts/runner/netcheck.swift`, `vm_diag.py`; boot flags reach every simulator boot through `INIX_SIM_BOOT_ARGS` (workflow input `boot_args`).

### Network: the simulators have a path; the earlier cause was the probe

- `netcheck` in the visionOS and iOS simulators: `getifaddrs` lists `en0` 192.168.64.3, `getaddrinfo example.com` ok, TCP connect to 1.1.1.1:443 succeeds (93.184.216.34 times out, a dead address), `SCNetworkReachability` flags 2 (reachable), `NWPathMonitor` `satisfied` on `en0`, `URLSession` GET `http://example.com/` gives `200`. Kickstarting `configd_sim`, `nsurlsessiond` and `cfnetworkagent` changed nothing (nothing needed fixing). The jobs `com.apple.configd_sim`, `nsurlsessiond` and `cfnetworkagent` run in the guest.
- So "no network path in the guest" (section 3) does not hold on this run. `pn-network` still prints `POSIXErrorCode 50: Network is down`: that is the probe's own connection to a non-existent host, not the guest. Not investigated further.
- `pn-urlsession` rebuilt without `waitsForConnectivity` returns in under 1 s on both simulators with `url error -1003 false false` (`cannotFindHost`: DNS answers NXDOMAIN for `example.invalid`), cells `watchos-sim-probes` and `visionos-sim-probes` both `pass`; the paired-watch case gives the same line. The 10.INIX-396 results, evidence and capability matrix are updated (urlsession runtime cells pass for watchOS and visionOS). Why the old build hung is not proven: with a path present `waitsForConnectivity` should not hang either; the VM image of the earlier runs may have differed.
- watchOS `netcheck` did not build (`no such module 'SystemConfiguration'`); the `pn-urlsession` and `pn-network` runs cover watchOS instead.

### Audio: not fixed

- `simctl boot --disabledJob`: the visionOS runtime has two audio jobs, `com.apple.audio.systemsoundserver-simd` and `com.apple.avconferenced`. Booting with each, and with both, still ends with `backboardd` SIGABRT in `_ReportRPCTimeout` / `AURemoteIO::Initialize` (PHASE) and `simctl launch com.apple.Preferences` exit 5 `SurfBoard probably crashed` (with both jobs disabled the launch gave no result in 45 s). PHASE runs inside `backboardd`, which cannot be disabled without the shell.
- Loopback device: BlackHole could not be installed (`brew install --cask blackhole-2ch` fails: no such cask in the offline tap, and `/opt/homebrew/Library/Taps` is a read-only file system). The one boot in that stage ran on the stock `Apple Virtual Sound Device` and crashed the same way.
- Host audio is healthy: `afplay` exits 0, `coreaudiod` runs, `Apple Virtual Sound Device` is the default input and output (2 ch, 48 kHz). The simulator audio RPC still times out. Second run with `boot_args` not dispatched: no flag worked.
- Ask for cluster-89 (.cluster epic 75): confirm the VM's `VZVirtioSoundDeviceConfiguration` has both an output stream with a `VZHostAudioOutputStreamSink` and an input stream with a `VZHostAudioInputStreamSource` bound to a real host audio backend, and that the host process running the VM may use the microphone (TCC). Then rerun this run 40248517446 recipe (`diag466=true`) and `visionos-sim-probes`. Until then `mh-avfoundation` (`vm_limit`) and the visionOS app cells stay blocked. Unproven: that the virtio stream is the cause.

### `sample` of `vs-storyboard`

With the fixed `pgrep`, the sample (visionOS) shows the main thread of the probe stuck in `UIStoryboard instantiateInitialViewController` -> `UINavigationController initWithCoder:` -> `UIViewController _populateInitialTraitCollection` -> `_UIGetCurrentFallbackTraitCollection` -> `_getCurrentFallbackEnvironment`, waiting for the display environment that SurfBoard/backboardd provides. So the hang is downstream of the audio crash, not a storyboard problem. `mh-avfoundation` on visionOS hangs in `+[AVPlayer registerForScreenConnectionChanges]` -> `FPSupport_GetDisplayVideoRangeNotificationSingleton` (the same missing display shell); on watchOS it aborts with signal 6 (audio RPC timeout).
