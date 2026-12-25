# watchOS and visionOS devices on Linux: run, UI test and standalone watch export (mo-4zvmmv)

A watchOS or visionOS app now starts on Linux as it does on a Mac: `installd` installs it, the platform's own shell (Carousel or SurfBoard) opens it, and XCUITest drives it.
Apple's 27.0 simulator runtimes run unmodified under `dxrun`. The stand-ins for launchd, CoreSimulator, the display, IOSurface and Metal are our own source.

Only public headers, published source, symbol names, log text and the behaviour of our own probes were used. No Apple code was disassembled, and no Apple file is in this repository.

## Commands

```sh
export INIX_SIM_RUNTIME=...      # RuntimeRoot/, Developer/ and Platform/ of the platform: what `scripts/ci/simrt-inputs.sh pull` prints
inix sim run  watchos  --alive 60 --screenshot watch.png  App.app
inix sim test watchos  --host-app App.app --xctest AppUITests.xctest --work DIR
inix sim run  visionos --alive 60 --screenshot vision.png App.app
inix sim test visionos --host-app App.app --xctest AppUITests.xctest --work DIR
```

`inix sim` calls `scripts/darwinuser/simdevice.sh`. The CI job `watchvision` calls the same script through `scripts/darwinuser/watchvision_linux.sh`, with the probe app `examples/sim-probe`.
The lane builds the app and its UI tests on Linux, checks that the app's own colour is on the screen (`watchvision_frame.py`), and requires both UI tests to pass.

## What a device needs

Each platform is a catalogue: `coresim_catalogue_watchos.json` and `coresim_catalogue_xros.json`. The job set names the daemons that start with the device.

| Daemon | Platform | Without it |
|---|---|---|
| `nanoregistryd` | watchOS | Carousel's main thread waits for the registry for ever |
| `systemstatusd` | watchOS | Carousel resends a failed XPC message until its stack overflows |
| `sleepd`, `nanotimekitd`, `relevanced`, `gizmoappd` | watchOS | The clock face never loads, so the start-up logo stays on the screen |
| `wakeboardd`, `vhmdd` | visionOS | SurfBoard stops. `wakeboardd` owns the headset's display |
| the power service (`com.apple.PowerManagement.control`) | both | `wakeboardd` stops before its first frame. `lshost` serves the name and refuses each request, because SurfBoard waits without a limit for a request that gets no answer |

- The watch opens the UI test runner through Carousel (`runnerLaunch: shell`). WatchKit stops an app that the shell did not open.
- `testmanagerd` needs the folder `data/var/db/com.apple.dt.automationmode`. Without it the app refuses the automation session, and XCTest reports "Lost connection to the application".
- `backboardd` runs with `DXRUN_RPC_MIN_MS=2000` (the job set's `jobEnv`). A request with a shorter limit for its answer then waits up to 2 seconds. All other limits stay exact.
- Touches need `SimulatorHID.framework` of the same platform. `simrt-inputs.sh` packs it from CoreSimulator's platform folder.
- The clock face does not stream its log (`LSHOST_NOLOG_JOBS`). Each streamed line looks up the caller's image, and the face loads over 800 images.

## Faults found in the loader, the emulator and the stand-ins

Each has a fixture that fails on the old build and passes on the new one.

| Fault | Effect | Fixture |
|---|---|---|
| No POSIX named semaphores | `wakeboardd` stops at its start | `sys814.c posix-sem` |
| The kernel's send-once right of a pending notification request counted as the program's own | Two ports that watch each other got a false notification | `brokerfeat.c` |
| A full free-range cache made `vm_allocate` fail | dyld stopped `backboardd` at random | `sys814.c vm-anywhere` |
| `mach_vm_read` had no answer | The virtual touchscreen had no usage page, so every touch was dropped | `sys814.c vm-read` |
| A `vm_remap` without copy inside one process made a copy | SwiftUI's AttributeGraph grows its table this way and lost a value it had just set. visionOS's home app aborted at random, and with it the tap or the next launch of a UI test | `sys814.c vm-remap` |
| `backboardd` allows a virtual touchscreen 32 ms for the answer to each question, which an emulated process under load does not always keep | One late answer makes it a device of no kind, and `backboardd` ignores its touches. The setting `DXRUN_RPC_MIN_MS` makes the limit longer | `sys814.c rpc-limit` |
| Shared `__ulock` waits stayed in one process | A Metal event could not wake another process | `sys814.c ulock-shared` |
| Every requested workqueue thread started at once | The clock face had over 180 threads on one lock, and app launches took over 60 s | `sys814.c coop-pool` |
| The user-mode counter ran at 62.5 MHz | Swift assumes Apple's 24 MHz, so `Task.sleep` returned at once and the daemons spun | `sys814.c timebase` |
| `getsockname` and `getpeername` had no answer for a socketpair | Network.framework refused the socket that connects each app to the render server's scene | `sys814.c pair-names` |
| A fileport could not give a socket to another process | No app could join that scene, so its window stayed empty | `brokerfeat.c`, `sys814_linux.sh broker` |
| `proc_info_extended_id` had no answer | The render server could not name a client's program, so it dropped each scene request | `sys814.c token-path` |
| Two processes disagreed on `CLOCK_MONOTONIC` by up to 1 s | Animations and time-outs between processes started late | `sys814.c boot-time` |
| An IOSurface lost its file before the receiver opened it, and a NULL surface was a crash | `backboardd` stopped at random on both platforms | `simgpu791.m` 793, NULL case |
| The display stand-in refused a swap callback with the caller's own queue, or with a block still on its stack | visionOS presented one frame and then no more | `swapprobe` case |
| RealityKit's PHASE audio engine cannot start without an audio device, and the render loop asked for it again for each frame | One frame in 4 to 10 s | `simgpu791.m --passes`, PHASE case |
| The request of each GPU run stayed in memory | `backboardd` grew by more than 1 GiB a minute on visionOS | `simgpu791.m --passes`, memory check |

## The visionOS picture

RealityKit draws the whole visionOS screen on the GPU, in two processes: `backboardd` renders, and `wakeboardd` shows the result. `softmtl` therefore shares textures and events between processes (`simgpu791.m`, messages 794 to 797).
Each of the two daemons has its own shader executor (`mtlhost`), which runs on the host's Vulkan driver. Lavapipe is enough.

RealityKit's renderer needed these parts of Metal in the executor. Each has a test on Lavapipe that fails on the old build (`runtime717.c`, `runtime721.c`, `metal-linux/selftest.py`).

- Stencil attachments, also in a texture of their own beside the depth texture, with 1 and 4 samples. Vulkan has one image for both, so the pass keeps the stencil in the depth image and copies it at its start and end.
- Face culling and winding.
- Arrays of textures and samplers that a shader takes by address.
- Colour outputs that share an attachment, each under its own function constant. The pipeline keeps the outputs that its constants select. RealityKit clears its 4K target with such a shader.
- The pixel formats `R8Uint`, `R8Sint`, `R16Unorm` and `Depth16Unorm`.
- Argument encoders that a program makes from descriptors (`newArgumentEncoderWithArguments:`), and mipmap generation.
- Depth textures that ask for shader writes.
- The pixel formats `BGRA10_XR` and `BGRA10_XR_sRGB`. CoreAnimation keeps the layers of each app window in them. It allocates the sRGB form and draws through a view in the other form, so both forms
  share one memory.
- Shaders that read an attachment which is a texture view. CoreAnimation blends its layers this way.
- Visibility results (`setVisibilityResultMode:offset:`). RealityKit stops drawing what no sample of an earlier frame showed.
- 16-bit integers from a vertex function to a fragment function. Lavapipe's compiler stops on them, so the translator widens them on a CPU device.
- The value zero for derivatives in a vertex function, which the Metal Shading Language allows only in fragment functions.

CoreAnimation can draw a layer with one large shader for all cases until the driver has compiled the layer's own shader. Lavapipe needed 298 s for the large one and 4 to 7 s for a layer's own, and
the screen stayed empty for that time. The catalogue therefore gives `backboardd` CoreAnimation's own switch `CA_DISABLE_GENERIC_SHADERS` (`jobEnv`).

SurfBoard refuses to open an app while the renderer waits for a shader library, so `simdevice.sh` translates the libraries that the catalogue names in `gpuLibraries` before the boot. The first run takes some minutes for it. Later runs use the cache.

SurfBoard ends an app in the background that does not answer a scene update within 10 s of real time. An emulated app often needs longer, so SurfBoard killed the app of a UI test in the middle of the test.
The simulator already has no such limit for an app in the foreground. The catalogue sets the system's own switch for both, `BKNoWatchdogs`, in SurfBoard's preferences (`shellPreferences`).
SurfBoard then logs "override default is set" where it sent the kill before.

SurfBoard keeps its layout locked until RealityKit has drawn its first frames, and an app that opens before that starts in the background ("Device is locked. Forcing sessions to background").
`backboardd` posts `com.apple.RealitySimulation.DisplayRevealFirstBoot` when it shows the shell for the first time. The catalogue names it (`shownNotification`), and `simbridge` waits for it before the first open.

The app's window follows its launch after some time: SurfBoard places the scene, the app joins the shared scene of the render server, and Lavapipe compiles the pipelines of the first frames.
On four busy cores this took about five minutes. The lane therefore looks at the screen every 10 s and ends the run when the app's colour is there.

A UI test needs that window too. XCTest sends an event when the main thread of the app is idle, and `backboardd` gives a touch to what it has drawn at that place. On a Mac the window is there by then. Here a frame takes
one to three seconds, and a tap could come before the window. It then went to the shell's hand menu behind it. In a traced run the tap came 3.9 s too early.
So `simdevice.sh test visionos` puts a library of our own into the test runner (`uiready/uiready.m`). For an app that the test started, it makes XCTest's wait before an event also wait until the user of the device looks at
that app. In a simulator the user looks straight ahead, where the window opens. `backboardd` says who is in front (`gazedApplicationPIDWithError:`) only to a program with an entitlement, so the small program `gazed` asks it,
once for each frame, and reports each change to the library. A window that is already in front costs no time.
A new app has 10 minutes for its window (`INIX_UIREADY_LIMIT`), and a covered window has a fifth of that, because the test may have to close an alert first. After that the test goes on without this wait.
The wait is only for apps that the test started: before each event XCTest also waits for the shell itself, and the shell is never the app in front. `uiready/selftest.m` tests both programs without a device, and the lane runs
it first.
