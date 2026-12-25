# Render plan: drawn windows for iOS-simulator and macOS apps under dxrun

Design for the coordinator. It does not implement anything. It covers the rows that still need a drawn UI:

- 10.INIX-748: iOS Simulator UIKit/WKWebView launch, input, screenshots, share sheet.
- 10.INIX-727: XCUITest and the VoiceOver UI test.
- 10.INIX-749: macOS WebKit render and screenshot.
- 10.INIX-752: WindowServer and CoreGraphics stand-in.
- 10.INIX-754: drawn views for a consumer app's iOS app.
- 10.INIX-507: macOS UI test session.
- The Metal rows 720 to 722 and the owner decision 10.INIX-633.

The rules of the earlier rows still hold. The work is black-box: no Apple binary is disassembled, decompiled, patched or symbolicated. Evidence is limited to:

- what the programs do at run time (bootstrap requests, crash text, log lines);
- names from symbol tables;
- public headers;
- Apple's published open source.

## Summary

- **The drawing stack itself works under dxrun on the CPU, and matches the Mac.** The AppKit render is byte-equal to the Mac oracle (run 43565053599). The UIKit render differs only in text glyphs (2.9 % of pixels; E6). A UIKit view tree in an iOS-simulator process renders to a PNG with `-[CALayer renderInContext:]` (section 6, E1). An AppKit view tree renders with `-[NSView cacheDisplayInRect:toBitmapImageRep:]` (E2). UIKit, AppKit, CoreText, CoreGraphics and ImageIO need nothing new.
- **What is missing is the system around the app, not the drawing.**
  - On iOS, SpringBoard (the FrontBoard host that gives apps their scenes) now starts beside backboardd. It stops at `Invalid condition not satisfying: [displays count] > 0` because there is no display (E4).
  - runningboardd stops after launchd job-protocol requests that nothing answers (E4).
  - WebKit asks launchd for its WebContent, GPU and Networking XPC services and gets nothing (E3).
- **No consumer job compares pixels.** consumer, LayoutDemo and consumer app check other things (section 4.1):
  - a scene and the accessibility tree (XCUITest, `idb describe-all`);
  - input (idb taps, keys, text);
  - "the screenshot exists, is larger than 5 KB, or changes after an input";
  - DOM state in WebKit;
  - CoreGraphics display-configuration results.

  So the consumer jobs open up in this order: a scene host first, then input and accessibility, then screenshots. GPU-exact pixels come last.
- **Apple's own render server on the GPU is possible but late.** It needs:
  - softmtl inside simulator processes (the runtime asks for `com.apple.metal.simulator`);
  - IOSurface (stubbed in dxrun today);
  - the QuartzCore shaders. 175 of QuartzCore's 228 iOS-simulator shaders translate today. The 53 refused fall into the open rows 721 (address spaces) and 722 (imageblocks for blur and tile shaders) (E5).

  It is the only route to Mac-like `simctl io screenshot` pixels, so 633 matters only for that track.

Recommended first three steps (section 3):

| Step | Size | Gate against the Mac |
|---|---|---|
| R1. A SimFramebuffer display stand-in: one display with the device type's size, scale and modes | M | SpringBoard gets past `[displays count] > 0`. `UIScreen.mainScreen` bounds, scale and nativeBounds in an app equal the Mac oracle |
| R2. 10.INIX-738 (launchd job protocol), first slice: what runningboardd and SpringBoard ask for | L | runningboardd stays up. The app's `RBSProcessHandle` and the job requests match the Mac oracle's `launchctl print` facts |
| R3. SpringBoard as the system app under `sim-launch`: the app gets a foreground scene | L, high risk | The app's scene reaches `foregroundActive`. Its key window frame and an accessibility dump of its views equal the Mac's |

R1 and R2 do not depend on each other and can run in parallel. R3 needs both.

The owner decisions are in section 5. The main one is whether stand-ins for CoreSimulator's host-side interfaces (SimFramebuffer, SimulatorHID, `com.apple.metal.simulator`) are allowed. That is the same class of permission 10.INIX-737 gave for launchd.

## 1. How a Mac draws, per target, and what has to run under dxrun

### 1.1 iOS simulator

The roles below are well known from public documentation and the names the processes use. Where this doc saw them under dxrun, the evidence is cited.

| Piece | Where on the Mac | Role | Under dxrun today |
|---|---|---|---|
| CoreSimulatorService (host, macOS) | Xcode's CoreSimulator.framework | Boots `launchd_sim`. Serves `com.apple.CoreSimulator.SimFramebufferServer` (displays and swapchain surfaces) and `com.apple.metal.simulator` (simulator Metal, run on the host GPU). Takes host input (Indigo HID) | iNIX stand-ins: `simctl.py` and `simlaunch.py` (663, 770, 778). Neither serves framebuffer, Metal or HID |
| `launchd_sim` | runtime | Starts the runtime's jobs and serves bootstrap and XPC | `lshost` serves the look-up and check-in of named jobs (699, 770). It does not serve the job protocol (738) |
| backboardd | runtime `/usr/libexec/backboardd` | Hosts `com.apple.CARenderServer` (QuartzCore's render server), display services, the HID event system and `PurpleWorkspacePort`. Loads the CoreSimulator plug-ins `SimFramebuffer.framework` (`SIMULATOR_FRAMEBUFFER_FRAMEWORK`) and `SimulatorHID.framework` (`SIMULATOR_HID_SYSTEM_MANAGER`) | Runs and checks in all 21 services (770). Its look-ups of `SimFramebufferServer` and `IndigoHIDRegistrationPort` fail, so it has no display and no input |
| SpringBoard | runtime `SpringBoard.app`, a launchd job (`POSIXSpawnType App`, 39 Mach services) | The system app: FrontBoard's scene manager (`com.apple.frontboard.systemappservices`), home screen, status bar server. Gives each app its `UIScene` | **Not run before this doc.** Under `sim-launch` it checks in its services, then asserts `[displays count] > 0` (E4) |
| runningboardd | runtime | Process states and assertions. FrontBoard and UIKit ask it about every app | **Not run before this doc.** It checks in, sends launchd job routines `0x2c8`, `0x3f0` and `0x2cf`, then traps (E4) |
| The app | | UIKit builds a `CALayer` tree. CoreAnimation commits it to `CARenderServer`. Layer contents are drawn on the CPU (CoreGraphics) or with Metal into IOSurfaces | Launches and stays alive (770, 778). It has no scene, so it has no window. Its views draw on the CPU (E1) |
| Render server path | QuartzCore in backboardd | Composites the layer trees of all processes with Metal (`MTLSimDriver` forwards to the host GPU) into SimFramebuffer swapchain surfaces | No display, no simulator Metal device, no IOSurface (dxrun answers `IOSurfaceRootUserClient` with `kIOReturnUnsupported`, so processes print `IOSurface not available`) |
| `simctl io screenshot` / video | host, from the swapchain surfaces | What consumer calls | None |
| Input | Simulator.app or idb → Indigo HID → SimulatorHID in backboardd → IOHIDEventSystem → the app | idb taps, keys, text | None |
| XCUITest | testmanagerd (runtime `/usr/libexec/testmanagerd`), XCTRunner, accessibility (AXRuntime in the app), synthesised events through backboardd | 727 and a consumer's UI tests | Not run. The runner needs the app's scene |

**Must run under dxrun for a drawn, testable iOS app:**

- Runtime processes: backboardd, SpringBoard, runningboardd, testmanagerd for XCUITest, and later the view services for the share sheet, plus the jobs those ask for (to be found row by row, as 699 and 770 did).
- iNIX-written host side: a bootstrap and job-protocol server (lshost + 738), a framebuffer server, a HID source, and a Metal device for the render server's GPU path. These replace CoreSimulatorService, so they are new code.

### 1.2 macOS

| Piece | Role | Under dxrun today |
|---|---|---|
| WindowServer (SkyLight) | Owns displays (IOMobileFramebuffer on Apple silicon) and every window. Composites the windows' IOSurfaces with Metal. Serves `com.apple.windowserver.active`, the CGS/SLS connection behind the CGDisplay, CGWindow, CGEvent and CGVirtualDisplay APIs. Gives screenshots (CGWindowListCreateImage, ScreenCaptureKit, needs TCC) | No server. `CGGetActiveDisplayList` returns 0 with 0 displays. `[NSApplication sharedApplication]` returns (E2). A bundled app aborts in HIServices at the `windowserver.active` look-up (688). `CGEventSourceCreate(HIDSystemState)` hangs (758) |
| The app (AppKit) | Draws views into layer or window backing stores. Layer-backed views draw only once they are in a window | AppKit's CPU path draws a view tree into a bitmap without a window (E2). The layer route without a window gives an empty layer (E2) |
| `loginwindow`, Dock, TCC | Aqua session, activation, permissions | None. 507's Mac VM problem (app activation in a background session) is the same need on the Mac side |

**Must run under dxrun:** a WindowServer, Apple's or a stand-in, for 752 (a consumer app's display tests, CGVirtualDisplay) and for any real window. Activation and foreground (507) come with it.

### 1.3 WebKit

WKWebView is the UI-process side of a multi-process engine. WebKit is open source, which documents its process model. There are three helper processes: **WebContent** (per site, JIT, sandboxed), **Networking** and **GPU** (canvas, media, and DOM painting into IOSurfaces). The UI process composites their layers (RemoteLayerTree) through CoreAnimation.

Under dxrun on macOS (E3):

- The app looks up `com.apple.WebKit.GPU`, `com.apple.WebKit.Networking` and `com.apple.WebKit.WebContent`. It sends routine `0x40000324` and then the bundled-XPC-service routine `0x400002c6` for each. Nothing answers.
- After `wk: created` it traps (signal 5).

In the simulator with no bootstrap, the page never finishes (120 s). Starting the services needs **10.INIX-738**: launchd's XPC-service job protocol, the wall 706 described. After that comes WebContent's JIT under qemu (open in 10.INIX-750), its sandbox (713) and IOSurface. Playwright's WebKit (consumer `files-browser-macos`, `macos-preview`) is its own WebKit build with the same XPC process model on macOS. Playwright also ships a Linux WebKit of the same engine (section 2.3).

## 2. Options

Sizes are agent working time: **S** up to 1 day, **M** 2 to 3 days, **L** about a week, **XL** 2 weeks or more. "Fidelity" means against the Mac oracle (the Mac runners are VMs with the paravirtual GPU).

### 2.1 iOS simulator: scenes, screens and pixels

| Option | What | Cost | Risk | Fidelity | Depends on 633? |
|---|---|---|---|---|---|
| **A. Apple's system, iNIX host side** (recommended) | Run backboardd, SpringBoard and runningboardd as the Mac does. iNIX supplies what CoreSimulatorService supplies: a display (SimFramebuffer), the launchd job protocol (738), HID input, and later a Metal device | L to XL in steps | High at SpringBoard: unknown further daemons, found one by one as in 699 and 770. Low at the display: a small C API (below) | Scenes, layout, accessibility, XCUITest: same code as the Mac, so EQ is possible | No, until pixels come from the render server |
| A-pixels-CPU. Screenshot by snapshotting the app's windows in the app (an injected dylib calls `drawViewHierarchyInRect:` or `renderInContext:`) | Gives `sim-launch --screenshot` without a GPU | M (after a scene) | Low. E1 shows the CPU path works | The app's own views are close (same UIKit, CoreText and CoreGraphics). Missing or different: system chrome outside the app's layer tree, visual-effect blurs and vibrancy, WKWebView content (out of process; use `takeSnapshot`), remote view services (share sheet). NEAR, with masks | No |
| A-pixels-GPU. CARenderServer composites on softmtl → mtlhost (Vulkan: RADV, or lavapipe in pods) into the SimFramebuffer swapchain. `simctl io screenshot` reads the swapchain | The Mac's path | XL | High. Needs softmtl built for the simulator, `com.apple.metal.simulator` answered or bypassed, IOSurface (public-API shim or dxrun user client), and the QuartzCore shaders: 175 of 228 translate today. The refusals are blur and tile shaders (imageblocks, 722) and `fixed_vert_*_gen/spc`, `backdrop_capture_*` (address spaces, 721), `fixed_frag_lph_*` (constant GEP) (E5) | Highest: Apple's compositor and shaders. Expect NEAR (rasteriser rounding), as 710/719 found for Metal | **Yes**: translator (iNIX) or metal2vulkan |
| B. Scene stand-in (no SpringBoard): iNIX speaks FrontBoard's client protocol to the app | | XL | Very high: a large private protocol (FBSWorkspace, BSServiceConnection), invented replies. Under today's rules it is the kind of route 706 refused | Low: everything system-side is invented | No |
| C. Lighter system app instead of SpringBoard (the runtime ships `CheckerBoard.app`, a set-up shell) | Fallback for R3 if SpringBoard's dependencies prove too deep | M probe | Unknown whether it opens third-party apps | As A for the app | No |

**The SimFramebuffer boundary.** backboardd loads `SimFramebuffer.framework` from CoreSimulator (the host product). It finds the plug-in through `SIMULATOR_FRAMEBUFFER_FRAMEWORK`, which `sim-launch` already sets (699). The plug-in's exported symbols (symbol table, 139 names) are a plain C API:

- `SFBConnectionCreate`, `SFBConnectionConnect` and `SFBConnectionCopyDisplays`, with display connected and disconnected handlers;
- `SFBDisplayGet{Mode,ModeCount,PreferredMode,CanvasSize,DeviceSize,DotPitch,Name,MaxLayerCount,...}`;
- `SFBDisplayCreateSwapchain`, `SFBSwapchainSwapBegin`, `...SwapAddSurface`, `...SwapSubmit` and `...SwapSetCallback`;
- `simFramebufferMessageAdd*` helpers, which build the Mach messages to `com.apple.CoreSimulator.SimFramebufferServer`.

There are two black-box routes. Either iNIX ships its own plug-in with these functions (its calls are traced, so the call order and arguments are observed), or iNIX serves the Mach service and Apple's plug-in stays in place. The first route is smaller and needs no private message format. Both are a stand-in for a private Apple interface, so they need the owner's yes (section 5, O1). The same holds for `SimulatorHID.framework`: it exports only the `SimHIDSystem` class.

### 2.2 macOS: WindowServer and CoreGraphics (752, 507, 758)

| Option | What | Cost | Risk | Fidelity | Depends on 633? |
|---|---|---|---|---|---|
| **D. WindowServer stand-in in dxrun** (recommended first) | Serve `com.apple.windowserver.active`: the connection, a display list with modes and reconfiguration callbacks, CGVirtualDisplay, an event source, and windows as CPU surfaces | XL | High: SkyLight's Mach protocol is private and large. Build it per call that LayoutDemo, consumer app and AppKit's start-up make, observed black-box. Needs O1-macOS | Display-config results (a consumer app's assertions are on modes, origins and callbacks, not pixels) can be EQ. Window pixels are CPU-composited: NEAR | No |
| E. Apple's WindowServer under dxrun | Supply IOMobileFramebuffer and IOAccelerator user clients in dxrun's IOKit (it has an `AppleParavirtDisplay` entry), plus softmtl for the compositor | XL+ | Very high: private kernel user-client methods, root-only start-up, and the WindowServer compositor's shaders on the translator | Highest | Yes |
| F. In-process AppKit snapshots only | `cacheDisplayInRect:` for a view or window, no WindowServer | S | Low (E2) | Views only. No display configuration, no activation | No |

### 2.3 WebKit (749; consumer mobile-connect, store screenshots, ios-connect-tauri; LayoutDemo ui-spike)

| Option | What | Cost | Risk | Fidelity | Depends on 633? |
|---|---|---|---|---|---|
| **G. Apple's WebKit under dxrun** (recommended for WKWebView and Tauri) | 738 starts WebContent, Networking and GPU as XPC services. Then the JIT under qemu (750), the sandbox (713), IOSurface, and on iOS the scene (R3) | L after 738 | Medium-high: the JIT and sandbox are unknowns, and painting needs IOSurface or the GPU process | DOM and JS results: EQ. Pixels: through the A or F pixel routes | Only for GPU-process pixels |
| H. Playwright's own WebKit on Linux for a consumer's Playwright specs (`files-browser-macos`, `macos-preview`) | Consumer-side change: `--project=webkit` on a Linux runner | S | Low | Same WebKit engine and version as Playwright's macOS build. Fonts, scrollbars and form controls are the Linux port's, so geometry asserts at 1440 and 390 px may move a few pixels. Needs O5 | No |
| I. WebKit with `DisableGPUProcess`-style settings or in-process painting | Fewer processes | M | WebKit's preferences can be read in its source, but WebContent stays out of process | Same as G | No |

### 2.4 How the Metal decision (633) enters

Only the GPU pixel routes (A-pixels-GPU, E) and WebKit's GPU-process painting run Apple shaders. Scenes, accessibility, input, XCUITest, display configuration and CPU screenshots do not. **633 is therefore not on the critical path of the first five steps.**

When the GPU track starts, the QuartzCore census (E5) adds QuartzCore to the translator's targets. Its refusals fall into classes already on 721 and 722, which supports the existing recommendation (`translator`). A cheap "measure first" check is G0 in section 3: put the same QuartzCore library through metal2vulkan.

## 3. Recommended order

Each step has a Mac oracle. The pattern is the one 699 and 770 used: `xctest-oracle.yml` with `script=`, the same probe on Linux, and a `*_eq.py` comparison.

| # | Step | Size | Gate (Mac oracle) | Needs |
|---|---|---|---|---|
| R0 | Image-compare tool and the CPU render probes as a lane: `cpurender.m` (sim and macOS) under dxrun against the Mac oracle (run 43565053599, section 6). The tool compares size, then per-pixel tolerance, then masks. First find why iOS-simulator glyphs differ (E6: 2.9 % of pixels, all text) | S | macOS route stays byte-equal (already true, E6). iOS-simulator route byte-equal once the glyph cause is fixed, else NEAR under O3 | - |
| R1 | **SimFramebuffer display stand-in**: an iNIX `SimFramebuffer.framework` plug-in (or server) with one display of the device type (iPhone 17 Pro; iPad for 754), its modes, scale and mask path. Swapchain surfaces are accepted and kept (no pixels yet) | M | SpringBoard gets past `[displays count] > 0`. In the app, `UIScreen.mainScreen` `bounds`, `scale`, `nativeBounds`, `nativeScale` and `maximumFramesPerSecond` print as on the Mac | O1 |
| R2 | **738, first slice**: the launchd job routines runningboardd and SpringBoard send (`0x2c8`, `0x3f0`, `0x2cf`, `0x3ec`), answered from the job plists lshost already reads | L | runningboardd stays up 120 s. The app's `RBSProcessHandle` names its bundle and `RBSProcessState` is running (oracle: the same probe on the Mac) | 738 (allowed by 737; un-defer) |
| R3 | **SpringBoard as system app** under `sim-launch` (catalogue `launchDaemons` + `LSHOST_SERVICES`): the app gets a scene. Find SpringBoard's further daemons one at a time (lsd/installd answers per 694/706, the `com.apple.metal.simulator` look-up, user notifications) | L, high risk | The app's `UIScene.activationState` is `foregroundActive`. The key window frame, safe-area insets and a recursive accessibility dump (labels, traits, frames) equal the Mac's | R1, R2 |
| R4 | **CPU screenshot** (14.INIX-810: first slice done, `sim-launch --springboard --screenshot PATH` from backboardd's kept frame, which is SpringBoard's own composite; the in-app dylib is no longer the route for apps under SpringBoard; 14.INIX-921: for an app with no SpringBoard `sim-launch --screenshot PATH` inserts the in-app snapshot library, scripts/darwinuser/appsnap, checked in the appshot lane: 99.9995% within 8/255 of the Mac's ScreenProbe screenshot): `sim-launch --screenshot PATH` (and the same through the consumer `simctl io` stand-in). An injected dylib draws the app's windows on the CPU, at the device's scale | M | Same pixel size as the Mac's `simctl io screenshot`. App area NEAR under O3 tolerance, status bar masked. The PNG exceeds 5 KB (a consumer's check) | R3 |
| R5 | **Accessibility tree out of the app**: an `idb describe-all`-shaped dump (`sim-ui describe`) | M | JSON equal to `idb describe-all` on the Mac for a consumer's ios-panel host and UIProbe (labels, frames, traits) | R3 |
| R6 | **Input**: taps, swipes, keys and text into backboardd's HID event system (IOHIDEvent from the published IOHIDFamily source, or a SimulatorHID stand-in under O1). CLI shaped like `idb ui tap/swipe/key/text` | L | UIProbe or IOSLab: a tap on a button changes its label. The frame hash changes after each input, as a consumer's ios-interactive checks. Event coordinates equal the Mac's | R3, O1 |
| R7 | **XCUITest**: testmanagerd + XCTRunner under dxrun; runner from 495/539 | L | `UITests` and `LaunchUITests` of 539 on iOS (then tvOS) pass as on the Mac. `XCUIScreen.main.screenshot()` size equals the Mac's | R3, R5, R6 (R4 for screenshots) |
| R8 | **WebKit processes** (macOS first, then sim): 738 for XPC services, JIT under qemu (with 750), sandbox | L | `wkprobe.m` prints `wk: finish` and `js iNIX <width>` as on the Mac (E3 oracle) | R2; R3 for the sim |
| R9 | **VoiceOver UI test** (490/506) and the share sheet (a remote view service: extension or XPC through 738) | L | 506's VoiceOver output and a consumer's ShareSheetUITests pass | R7, R8 |
| G0 | Measure: QuartzCore's metallib through metal2vulkan beside air2spv (input to 633) | S | Counts in this doc's E5 form | - |
| G1 | GPU path set-up in the simulator: softmtl built for the simulator, `com.apple.metal.simulator`, IOSurface by its public API (shim) with cross-process ports (670 memory entries) | L | `metalrun598` in a simulator process: 53/53 equal to the Mac (as 710 on macOS) | 633 |
| G2 | QuartzCore translator remainder: the `fixed_*` and `backdrop_capture_*` variants (fold into 721), blur and tile imageblocks (fold into 722) | M + L | QuartzCore census 228/228. Then G3 | 721, 722 |
| G3 | CARenderServer draws into R1's swapchain. `simctl io screenshot` reads the swapchain (system chrome, blurs and WKWebView included) | XL | Full-screen screenshot NEAR the Mac's under O3, with blurs | R1, R3, G1, G2 |
| M1 | **WindowServer stand-in, display slice** (752): displays, modes, configuration transactions and callbacks, CGVirtualDisplay; also the HID-state event source (758 part 1) | XL | a consumer app's `ci_macos_*` tests and `spike-macos-modes` probe JSON `all_proven` (their own assertions are the oracle, as 758 does). a consumer app's 29 gesture tests | O1-macOS |
| M2 | WindowServer stand-in, windows slice: a bundled app (MacLab) starts, activates and has a window. CPU window snapshots. Then 507 (macOS XCUITest) | XL | MacLab lifecycle EQ (688). 495's macOS runner variants | M1 |

**Why this order.** R1 and R2 are small and independent, and each removes a stop that E4 actually observed. R3 is the step every iOS consumer job waits for: no scene, no windows. R4 and R5 come before input because they are cheaper and already satisfy a consumer's real-code, store-screenshot and part of the panel jobs. G* is last because no consumer checks GPU pixels, and it needs 633, 721 and 722. M1 can run beside the iOS track once O1 covers macOS. M1 does not need M2 to unblock a consumer app's display tests.

## 4. Consumer jobs per step

### 4.1 What the consumers check (survey of the `.base` checkouts, 2026-11-14)

- **consumer** (Tauri app; SwiftUI/UIKit test hosts). `apple-acceptance` suites:
  - real-code: `simctl io screenshot`, size > 5000 bytes;
  - device-profiles: JPEG magic byte;
  - device-input and ios-interactive: idb input, and the frame SHA-256 must change;
  - ios-panel: `idb describe-all` labels;
  - mobile-connect: WKWebView DOM geometry.

  Other consumer jobs:
  - `ios-connect-tauri`: XCUITest element frames, plus `simctl ui` appearance;
  - `ios-share`/`-ui-test`: XCUITest with the share sheet and the Files app;
  - `ios-store-screenshots`: artefact only, with `simctl status_bar override`;
  - full-regression `macos-preview`: Playwright WebKit, file not empty;
  - `files-browser-macos`: Playwright WebKit, DOM text and roles;
  - `host-agent`: a launchd agent streaming frames (751).

  Board rows 35.1746, 35.1749 and 35.1750.
- **LayoutDemo**:
  - `ci.yml macos`: display tests skipped for 752 (`CGGetActiveDisplayList` with `CI_REQUIRE_DISPLAY=1`, mode change and rollback, rotation, private symbols);
  - `ci.yml ios`: drawn views and iPad skipped for 754 and 770;
  - `spike-macos-modes`: CGVirtualDisplay;
  - `ui-spike macos`: the WKWebView `ui-painted` event from `requestAnimationFrame`.

  Board row 2.740.
- **consumer app**: `platform-tests macos` skips 32 tests for 758 (CGEventSource hang and the others). `licence-vm-validation-macos` is `if: false` (needs a GUI app, pf and clock control). Board epic 6.
- **No Apple job compares pixels with a baseline.** The only pixel baselines are a consumer's Linux Chromium `toHaveScreenshot` specs (`maxDiffPixelRatio: 0.02`).

### 4.2 Unblocked per step

| Step | Consumer jobs it unblocks (alone or completes) | Board rows |
|---|---|---|
| R0 | none directly (iNIX's own gate tool) | - |
| R1 | none alone. LayoutDemo iPad device type comes with it | 754 (part) |
| R2 | none alone. Also the base of consumer host-agent (751) and a consumer app's `launchctl managername` (753) | 738, 751, 753 (part) |
| R3 | LayoutDemo `ci ios` "drawn views" (with R4). The launch part of consumer apple-acceptance on a real scene | 754, 748 (part) |
| R4 | consumer real-code, device-profiles (iOS frames), ios-store-screenshots (O4), LayoutDemo `ci ios` drawn-view check | 748 (part), 754, 35.1750 (part) |
| R5 | consumer ios-panel (with R6) | 748 (part) |
| R6 | consumer device-input (iOS part), ios-interactive, ios-panel | 748 (part) |
| R7 | 727 iOS XCUITest cells. consumer ios-connect-tauri (with R8), ios-share-ui-test (with R9). Then tvOS (needs a tvOS SimFramebuffer display and PineBoard) | 727, 748 |
| R8 | 749 (WKWebView render via DOM); consumer mobile-connect, ios-connect-tauri, store screenshots content; LayoutDemo ui-spike (paint event); Tauri app start (755 cold start) | 749, 755 (part), 35.1749 (if not H), 35.1750 |
| R9 | 727 VoiceOver cell; consumer ios-share-ui-test | 727, 748 |
| H (consumer) | consumer files-browser-macos, macos-preview at once | 35.1749 |
| G0 to G3 | no consumer job (fidelity only): blurs and system chrome in screenshots; Icon Composer's Metal path shares G1 (720) | 633, 720 to 722 |
| M1 | LayoutDemo `ci macos` display tests, spike-macos-modes; consumer app gesture tests (758 part 1) | 752, 758, 2.740 (part) |
| M2 | 507 macOS UI test; consumer app licence-vm GUI part; MacLab lifecycle (688 remainder) | 507, 688 |

Rough total to the end of 748's iOS cells (R1 to R9): about 8 to 10 agent-weeks, most of it in R3, R6 and R7. M1 adds about 3 weeks. The G track adds about 4 to 5 weeks after 633.

## 5. Owner decisions

| # | Decision | Why it is the owner's | Recommendation |
|---|---|---|---|
| O1 | Allow black-box stand-ins for **CoreSimulator's host-side interfaces**: the SimFramebuffer display and swapchain plug-in, SimulatorHID input, and `com.apple.metal.simulator`. They are private Apple interfaces, built from symbol names and observed calls, in the same way 737 allowed a launchd job-protocol stand-in (738) | The rules so far allow private-protocol stand-ins only for launchd (737). Without O1 there is no display, so SpringBoard never comes up (E4) and 748, 727 and 754 stop at launch | **Yes.** These are the parts of Xcode's CoreSimulator that iNIX replaces anyway; no runtime binary is changed |
| O1-macOS | The same for **WindowServer's client protocol** (`com.apple.windowserver.active`, SkyLight). Alternatively, IOMobileFramebuffer user clients so Apple's WindowServer runs (option E) | Private protocol; needed for 752, 758 part 1, 507 | Yes to D (stand-in), with scope set by a consumer app's and a consumer app's calls |
| O2 | **633**: the Metal path | Already the owner's | `translator`, as before. It is needed only from G1 on. QuartzCore adds no new refusal class (E5). If in doubt: `measure first` = G0 (S) |
| O3 | Screenshot tolerance against the Mac. Proposal: same size, at least 99 % of pixels within 8/255 per channel (E6's UIKit text gap, 2.3 % above 8/255, would fail this until R0 finds its cause), status bar and home indicator masked. Blurs and vibrancy masked until G3 | iNIX's gates have mostly been byte-equal; screenshots cannot be | Accept NEAR for screenshots. Consumers do not compare pixels |
| O4 | a consumer's **store screenshots** (35.1750) are App Store assets. May they come from the CPU path (R4: no system blur, own status bar via `status_bar override`)? Or should they wait for G3? | Product output, not a test | Ship from R4 if the screens have no blur or vibrancy. Otherwise wait for G3 |
| O5 | a consumer's Playwright macOS specs on **Playwright's Linux WebKit** (option H) instead of macOS WebKit under dxrun | Changes what the job proves (engine, not the macOS port) | Yes as the route for these two jobs. 749 still delivers WKWebView for Tauri and LayoutDemo |

Not owner decisions (the coordinator's): un-deferring 738; the order of the steps; an idb-shaped CLI for consumer (`idb_companion` is a Mac program, so a consumer's tests switch to iNIX's CLI); CI sizing for render lanes.

## 6. Evidence (this row's experiments)

Host <ci-node>, consumer root and runtime of 10.INIX-742 (`DXROOT` .../dxroot/73c6ddf8..., iOS 27.0 24A434 `SIMROOT`), dxrun of that setup. Scratch under `.data/_host/tmp/inix-render`. Every run was bounded (`systemd-run --user --scope -p IOWeight=10 timeout ...`). Probe sources and the oracle script are in `docs/research/artifacts/inix-render-plan/`.

| # | Experiment | Result |
|---|---|---|
| E1 | `cpurender.m` for the iOS simulator under `sim-run` (no backboardd, no scene): a UIView with a rounded red box, a UILabel and a system UIButton; `renderInContext:` at 240x120, scale 1 | Exit 0. `render 240x120 fnv 810d10699cbfec05 nonbg 4263`, PNG written. The picture shows the box, "Hello iNIX" and the blue "Tap" button. The process printed `IOSurface not available` three times (dxrun's IOSurface stub) and went on |
| E2 | The same for macOS under `darwin-run`: a layer-backed NSView tree with `renderInContext:`; an NSBox, NSTextField and NSButton tree with `cacheDisplayInRect:toBitmapImageRep:`; then `CGGetActiveDisplayList` and `[NSApplication sharedApplication]` | Layer route: `nonbg 0` (background only; layer-backed views without a window are never drawn). AppKit route: `cache 240x120 fnv 419904f6a0c4da79 opaque 6101`. The PNG shows the box, label and push button. `CGGetActiveDisplayList err 0 count 0`. `NSApplication ok` |
| E3 | `wkprobe.m`: WKWebView loads an HTML string, 120 s limit. macOS under `darwin-run` with `DXRUN_BOOTSTRAP_SELF=1`; simulator under `sim-run` | macOS: look-ups of `com.apple.WebKit.GPU`, `.Networking`, `.WebContent` with routine `0x40000324`, then `0x400002c6`, all "no such service". After `wk: created` the process traps (signal 5, exit 133). Also unanswered: `com.apple.windowserver.active`, `pluginkit.pkd`, `runningboard`, `tccd`. Simulator: `wk: created`, `wk: loading`, then `wk: timeout` (no navigation callback in 120 s) |
| E4 | `sim-launch` of the consumer ConsumerApp with the catalogue's `launchDaemons` set to backboardd, runningboardd and SpringBoard, and all three started as services (`LSHOST_SERVICES=3`; a copy of `simlaunch.py` in scratch, not committed) | Without `LSHOST_SERVICES`, only backboardd starts. It waits on `com.apple.runningboard` and the app never starts (600 s). With it: runningboardd checks in `com.apple.runningboard` and `resource_notify`, sends `0x400002cf` ("com.apple.runningboardd"), `0x400002c8`, `0x400003f0` and `0x400003ec`, and traps (signal 5). SpringBoard looks up `com.apple.metal.simulator` and `com.apple.metal.simulator.SpringBoard`. It checks in `frontboard.systemappservices`, `posterboardui.services`, `siri.activation.service` and `usernotifications.systemservice`. It looks up display services and `CARenderServer`, then traps with x0 text `Invalid condition not satisfying: [displays count] > 0`. The app starts and prints its line (`ConsumerApp: started`) |
| E5 | `census611.py` on the runtime's `QuartzCore.framework/default.metallib` (iOS 27.0 simulator) | 228 functions: 175 translated (8 kernel, 25 vertex, 142 fragment), 53 refused. 44 refused for `air.imageblock`: `*_blur_*`, `downsample_*`, `tile_*`, `compute_simd_blur_*`, `tile_average_luma*`, `compute_clear`. 6 for `pointer mixes {addr64, global}`: `fixed_vert_{lph,lpf}_{spc,gen}`, `backdrop_capture_compute_tile_{lph,lpf}`. 3 for `unsupported constant 'getelementptr'`: `fixed_frag_{lph_cph,lph_cpf,lpf_cpf}` |
| E6 | Mac oracle: `oracle-render.sh` through `xctest-oracle.yml`, run 43565053599 (runner xcode27, macOS 26.5, Xcode 27.0, iOS 27.0 runtime; capture `artifacts/inix-render-plan/mac-oracle-43565053599.txt`) | **macOS AppKit route byte-equal**: Mac `cache 240x120 fnv 419904f6a0c4da79 opaque 6101`, the same hash as dxrun. The Mac's layer route is also `nonbg 0`, so that is AppKit behaviour, not a dxrun gap. Mac `CGGetActiveDisplayList` gives count 1 (dxrun 0). **iOS simulator route NEAR**: Mac `fnv 3da9f50025d65103 nonbg 4405` vs dxrun `810d10699cbfec05 nonbg 4263`. Same size; 835 of 28800 pixels differ, 665 by more than 8/255 (max 129). All of them lie in the text box x 81-165, y 27-92 (the label and button glyphs); background and rounded box are equal. Cause not yet known: text rasterisation (font smoothing or the font files of a different runtime build; the Mac's iOS 27.0 build is not printed) is R0's first item. WebKit on the Mac: `wk: start, commit, finish`, `js iNIX 320`, exit 0 (the E3 target). iPhone 17 Pro `simctl io screenshot`: 1206x2622 PNG (R4's size target) |

Not tried here, left to the rows: SpringBoard after a display (R1); the metal2vulkan count for QuartzCore (G0); WebKit in the simulator with a bootstrap server.

### Reproduce

```
. <consumer home>/env.sh   # DXRUN DXROOT SIMROOT QEMU INIX_CLANG INIX_SDK_* INIX_SIM_RUN INIX_DARWIN_RUN INIX_SIM_LAUNCH ...
A=docs/research/artifacts/inix-render-plan; T=<scratch>; export TMPDIR=$T/tmp
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
  -framework UIKit -framework Foundation -framework CoreGraphics -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o $T/cpurender-sim $A/cpurender.m
"$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
  -framework AppKit -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o $T/cpurender-mac $A/cpurender.m
SIMHOME=$T/simhome systemd-run --user --scope -p IOWeight=10 timeout 900 $INIX_SIM_RUN 800 $T/cpurender-sim $T/sim.png
systemd-run --user --scope -p IOWeight=10 timeout 900 $INIX_DARWIN_RUN 800 $T/cpurender-mac $T/mac.png
# E3: same flags with -framework WebKit for wkprobe.m; macOS with DXRUN_BOOTSTRAP_SELF=1
# E4: INIX_SIM_CATALOGUE=<catalogue with launchDaemons [com.apple.backboardd, com.apple.runningboardd, com.apple.SpringBoard]>,
#     simlaunch.py with env["LSHOST_SERVICES"] = number of launchDaemons; sim-launch --alive 240 ConsumerApp.app; read Logs/launch-*.log
# E5: python3 -I scripts/metal-linux/census611.py <dir with QuartzCore__sim@iphonesimulator.metallib> <out> --json <file>
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX -f ref=inix-render-plan -f script=$A/oracle-render.sh -f runner=xcode27
```

## 7. Proposed board rows

The coordinator assigns numbers. All rows are epic 10, black-box only, with the Mac oracle through `xctest-oracle.yml` `script=`.

| Proposed row | Title | Deps | Size |
|---|---|---|---|
| R0 | Render gate tool: image compare (size, tolerance, masks) and the CPU render probes as a lane against the Mac oracle (14.INIX-806, done: the tool is scripts/darwinuser/imgcmp.py, the lane is scripts/render/cpurender-lane.sh, check.sh step 14) | - | S |
| R1 | Simulator display: iNIX SimFramebuffer stand-in (display, modes, swapchain accepted), iPhone and iPad device types | O1 | M |
| R2 | 738 slice: launchd job routines for runningboardd and SpringBoard (`0x2c8`, `0x3f0`, `0x2cf`, `0x3ec`) | 738 un-deferred | L |
| R3 | SpringBoard as system app under `sim-launch`: foreground scene for the app; accessibility dump equal to the Mac | R1, R2 | L |
| R4 | `sim-launch --screenshot` / `simctl io screenshot` stand-in from the CPU (in-app window snapshot) | R3, O3 | M |
| R5 | `describe-all`-shaped accessibility dump CLI | R3 | M |
| R6 | Simulator input: tap, swipe, key, text into backboardd's HID system; idb-shaped CLI | R3, O1 | L |
| R7 | iOS XCUITest under dxrun (testmanagerd, XCTRunner); then tvOS | R3, R5, R6 | L |
| R8 | WebKit processes under dxrun (XPC services through 738, JIT, sandbox): macOS, then the simulator | R2 (R3 for sim), 750 | L |
| R9 | VoiceOver UI test and the share sheet (remote view service) | R7, R8 | L |
| G0 | QuartzCore metallib through metal2vulkan (input to 633) | - | S |
| G1 | Simulator GPU set-up: softmtl for the simulator, `com.apple.metal.simulator`, IOSurface public-API shim with cross-process ports | 633 | L |
| G2 | QuartzCore translator remainder (fold into 721 and 722) | 721, 722 | M+L |
| G3 | CARenderServer composites into the swapchain; full-screen screenshots from the render server | R1, R3, G1, G2 | XL |
| M1 | WindowServer stand-in, display slice: displays, modes, configuration, callbacks, CGVirtualDisplay, HID-state event source | O1-macOS | XL |
| M2 | WindowServer stand-in, windows slice: app activation and windows; then 507 | M1 | XL |

## 8. R1 results (14.INIX-807)

The owner allowed black-box stand-ins for CoreSimulator's host side on 2026-11-14. The coordinator set R1's gate and moved the in-app UIScreen check to R3 (14.INIX-809). This section records what R1 delivered and the evidence for it.

### What ships

- `scripts/darwinuser/simfb/`: the iNIX `SimFramebuffer` plug-in. `sim-launch` points `SIMULATOR_FRAMEBUFFER_FRAMEWORK` at it through `INIX_SIM_FRAMEBUFFER`, which the consumer setup builds into `$INIX_HOME/lib`. The plug-in has:
  - one display, with the panel taken from `SIMULATOR_MAINSCREEN_*` of the device type (or `INIX_SFB_DEVICE`);
  - the mode and getter values that Apple's plug-in returns on the Mac (sfbprobe, Mac runs 43572001579, 43572476016 and 43573033566);
  - a swapchain object, with no swaps begun yet;
  - the display-updated handler, called once;
  - look-up by device name.

  Functions that are not covered go to traced trampolines.
- `scripts/darwinuser/iosurf/`: the IOSurface stand-in, the part pulled forward from G1 (14.INIX-817). It interposes the public C API (IOSurfaceRef.h): create, lookup, lock and unlock with the seed, base address, size, bytes per row, pixel format, values and use count. Surfaces are files under the device's `tmp/inix-iosurface`, mapped shared, so a lookup by ID works across processes. Every other IOSurface function is logged and forwarded. `sim-launch` inserts it (`INIX_IOSURFACE`) into every job and into the app.
- `sim-launch` additions:
  - `LSHOST_SERVICES`: every `launchDaemons` job is started as a service;
  - `INIX_JOB_ENV_<label>`: per-job diagnosis words;
  - the stand-ins' log settings are passed through.
- Probes:
  - `fixtures/screenprobe.m`;
  - `simfb/sfbprobe.m`, which calls Apple's plug-in by name on the Mac;
  - `oracle807.sh`;
  - `cadisplay_eq.py`.

### Gate

| Part | Evidence |
|---|---|
| SpringBoard past `[displays count] > 0` | Iterations 5 to 17: SpringBoard checks in its services and keeps running after the display check. It later stops on RunningBoard (`invalid pid for <inert:[anon<SpringBoard>:-1]*>`), which is R2 (14.INIX-808) |
| CADisplay.mainDisplay equals the Mac's | Consumer check step 7 runs `cadisplay_eq.py`. iPhone 17 Pro: name `LCD`, deviceName `primary`, bounds and frame `{{0, 0}, {1206, 2622}}`, mode `1206 x 2622 internal_panel (fixed)`, displayType 0. All 8 lines are equal; `uniqueId` is per device. Mac run 43573033566. It also passes with the default catalogue (backboardd only). Without the stand-ins (main's set-up), the app gets no display: `cadisplay none`, and the gate exits 1 (iteration 19) |
| IOSurface probe 22/22 | Consumer check step 6: `fixtures/iosurf.c` under `sim-run` with the stand-in. Its output equals the Mac's 22 lines (10.INIX-663 run 41581646533). Without the stand-in, every create returns NULL (`IOSurface not available`) |

### What R1 found on the way

- QuartzCore's display set-up in backboardd follows this order:
  1. `SFBConnectionCreate(0, name)`, `Connect`, `CopyDisplays`;
  2. type, name and UID;
  3. `GetCurrentMode` and `GetDeviceSize`;
  4. `SFBDisplayCreateSwapchain(display, 2, 0, &error)`, with the size in d0 and d1;
  5. `SetDisplayUpdatedHandler(connection, main queue, ^(SFBDisplayRef, unsigned long))`.

  Before IOSurface worked, CA logged `IOSurface not available` and an initial main screen of `{0, 0}`. With the stand-in, it logs `{1206, 2622}` scale 3.
- **CA answers apps only after the first display update.** Until the handler is called, a CADisplay request from an app gets no reply. On the Mac, Apple's plug-in made no handler call to a second client within 5 s, so calling the handler once (flags 1) is iNIX's own choice. It is not observed Apple behaviour. After the update, CA looks the display up with `SFBConnectionCopyDisplayByUID(connection, "primary")`, which passes the device name and not the UID.
- **The UIKit text gap is caused by screen scale.** Without a display, UIKit uses scale 1; the Mac uses 3. With the view tree forced to scale 3 (`traitOverrides.displayScale` and `contentsScale`), the label is byte-equal to the Mac. At first the system button's title was 1 px off (172 px). That came from the probe: the forced scale did not reach the button (`traitCollection.displayScale` stayed 1), so UIKit centred the title on whole points (x 108 and not 107.667). With `updateTraitsIfNeeded` the whole render is byte-equal to the Mac (fnv `3da9f50025d65103`, Mac run 43565053599; `fixtures/btnprobe.m`, Mac oracle `oraclebtn.sh` run 43577443166: title at x 107.667 with the real screen scale 3, render fnv `3da9f50025d65103` with and without forcing). No stand-in or Apple-code change is needed. R3 must still show it at the real screen scale, with no forcing.
- **iPad.** The Mac's plug-in gives 2048×2732 and dot pitch 264 for the iPad Pro 12.9-inch (4th generation), and CADisplay agrees. `sim-launch` itself supports only the iPhone 17 Pro until 10.INIX-754.
- **Still open for R3 and later rows:**
  - swaps (`SwapBegin` returns NULL; no pixels reach a swapchain);
  - IOSurface mach-port and XPC transfer (G1);
  - a UIScreen in the app, which needs SpringBoard's `frontboard.systemappservices` and so R2.
