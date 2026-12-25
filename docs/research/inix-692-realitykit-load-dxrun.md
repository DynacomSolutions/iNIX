# 10.INIX-692: RealityKit load under dxrun without a Metal/IOAccel device

Goal: run the RealityKit load step of `.github/workflows/reality-oracle.yml` (the loader in `artifacts/inix-680/loader-main.swift`:
`Entity(contentsOf:)` on `Scene.usdz` and `Scene.reality`, then a dump of the entity tree) on Linux under dxrun, and match the Mac oracle
(`docs/research/evidence/inix-249-oracle.txt`, the load section).

Result: **2 EQ, 0 DIFF, 0 refused.** Both loads print the same tree as the Mac (`artifacts/inix-692/dxrun-load.txt`,
`scripts/reality/reality692.py compare`). It took three things: a software Metal device (`scripts/darwinuser/softmtl`), CoreRE's resource
trees in the root, and a dxrun fix that makes libdispatch timers fire. `reality-oracle.yml` is deleted and leaves `RETAINED` in
`scripts/ci/no_mac_runners.py`.

All of this is black-box work: observed behaviour (os_log, syscall traces, dladdr names, Mac `sample`), public headers and Apple's
open-source libdispatch, libpthread and XNU code. No Apple binary was disassembled, decompiled or patched.

## 1. Before: CoreRE traps without a Metal device

The loader traps (`brk #1`, SIGTRAP, exit 133) inside `re::Engine::init`, right after
`-[MTLIOAccelServiceGlobalContext init]: IOServiceAddMatchingNotification failed`. dxrun has no IOAccelerator service, so
`MTLCreateSystemDefaultDevice` returns nil (inix-680 section 6). The capture with this row's dxrun is in
`artifacts/inix-692/dxrun-load-nodevice.txt`.

## 2. softmtl: a software MTLDevice

`scripts/darwinuser/softmtl/` builds `softmtl.dylib` (arm64 macOS) with the host clang and lld against the root's MacOSX.sdk:

    sh scripts/darwinuser/softmtl/build.sh $ROOT/Applications/Xcode_27.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk /var/tmp/inix-692/softmtl.dylib

On a Mac, use `CC="xcrun clang" SOFTMTL_LD=" "`. It is loaded with `DYLD_INSERT_LIBRARIES`, and a `__DATA,__interpose` section replaces
these functions:

- `MTLCreateSystemDefaultDevice`, `MTLCopyAllDevices` and `MTLCopyAllDevicesWithObserver` return one `INXDevice`. Set
  `INIX_SOFTMTL_DEVICE=0` to pass through to the real device.
- `softmtl.m` implements the device and its objects:
  - buffers are page-aligned host memory;
  - textures have one plane per slice and level, with a pixel-format table;
  - blit commands run when the command buffer is committed;
  - libraries read the function names and types from the metallib function list;
  - pipeline states, events, heaps and argument encoders are kept as plain objects;
  - command buffers call their scheduled and completed handlers.
- Compute dispatches and draws are counted but not run. The device states this in its name ("no shader execution") and in a
  `softmtl: not executed: ...` line.
- `supportsFamily:` is true only for Common1–3 and Mac2.
- A selector that the device lacks is logged as `softmtl: miss CLASS SEL` and answered with zero.
- `softlink.m` handles CVDisplayLink. It tries the real call first. When that fails (under dxrun it returns -6661, no display), it
  makes a software link that ticks at 60 Hz once started.
- `oslog.c` copies every `_os_log_impl` (and its error, fault and debug variants) to stderr when `INIX_SOFTMTL_OSLOG=1`: the format
  string and its scalar and C-string arguments. This was the main tool for comparing the dxrun and Mac runs step by step.
  `INIX_SOFTMTL_OSLOG_BT=TEXT` adds a backtrace to each message that contains TEXT.
- Other switches:
  - `INIX_SOFTMTL_TRACE=1` traces calls (`2` adds backtraces);
  - `INIX_SOFTMTL_SYM=ADDR,...` prints the dladdr image and symbol for each address, to name the frames of a dxrun backtrace;
  - `INIX_SOFTMTL_MSGS=1` turns on `instrumentObjcMessageSends`.

With softmtl, CoreRE gets past `re::Engine::init`:

- it builds its 834 CoreRE functions and MPSImage's 1837;
- it compiles its pipeline states;
- it starts its render and job threads.

The probe uses the misses seen in the logs. On the Mac it logs `INXBuffer iosurface` and `INXDevice supportsTextureSwizzle`. Under dxrun
it also logs `targetDeviceArchitecture` and `supportsDynamicAttributeStride`. None of these changes the result.

The software device is enough for the load. A temporary probe step on the Mac oracle (run 42124715879, probe B) built softmtl with
`xcrun clang`, ran the same loader with it on the Mac, and printed the oracle's tree (exit 0; `artifacts/inix-692/mac-probe-softmtl.txt`).
The load needs no shader results.

The 598 metal2vulkan path (AIR → SPIR-V → Vulkan) is not wired in. Running CoreRE's compute and render work on a Linux GPU is a
follow-up for rendering, not for this check.

## 3. Root: CoreRE resources

The root of inix-680 had only each framework's Info.plist. RealityKit's load also reads the following, which this row adds to
`scripts/darwinuser/root/system.txt` (sysvol.py `tree` lines):

- `CoreRE.framework/Versions/A/Resources`: `default.metallib`, the `.rematerial` and `.rematerialdefinition` files, and the rest. Without
  them `newLibraryWithURL:` is called with a nil URL.
- `RealityFoundation.framework` and `RealityKit.framework` Resources.
- The Resources of seven MetalPerformanceShaders sub-frameworks: MPSCore, MPSFunctions, MPSImage, MPSMatrix, MPSNDArray,
  MPSNeuralNetwork and MPSRayIntersector. Without them MPS asserts `metallib not found: default.metallib for ... MPSImage`.
- `/usr/lib/usd` without its `.dylib` files (the USD plug-in `plugInfo.json` tree). Without it the USDZ load crashes with SIGSEGV in
  `ArGetAvailableResolvers`.

## 4. The hang: no libdispatch timer fired under dxrun

With the device and the resources in place, both loads hung: no dump, and the run ended at its time limit.

The os_log copy shows where the dxrun run leaves the Mac's path (`artifacts/inix-692/dxrun-hang-before-fix.txt`):

- the Mac logs `AssetLoadRequest started loading first asset` for the `PrimitiveSphere` mesh and the material, then `... succeeded
  loading` straight away;
- under dxrun, `succeeded` never comes.

The thread backtraces show where it waits. They come from `DXRUN_BT=-36`, a new switch that prints the frame-pointer chain at each Mach
trap -N, with frames named by `INIX_SOFTMTL_SYM`:

- one thread waits in `_dispatch_semaphore_wait_slow` ← `realityio::LiveSceneManager::updateLiveSceneImpl(shared_ptr<EngineQueueManager>,
  bool)`;
- the loader polls the load queue every 50 ms;
- 63 TBB workers are idle.

The Mac `sample` taken during loads (run 42124715879) shows what moves the load on. The main thread runs
`block in re::AssetManager::updateNeedManualTicks()` → `re::AssetManager::update(bool, bool)`, so the asset manager is ticked from the
main queue. The display link does not drive it: CoreRE creates a CVDisplayLink, sets its callback and display, and never calls
`CVDisplayLinkStart`, on the Mac as well (probe A, `artifacts/inix-692/mac-probe-realdevice.txt`). Starting softmtl's software link
made no difference.

A small test (`artifacts/inix-692/dispatch-timers.m`, results in `dispatch-timers.txt`) isolates the fault. Under dxrun, `dispatch_after`
and dispatch timer sources never fired on any queue: main, global or serial. An `NSTimer` (a CFRunLoop timer) did fire.

The cause is the delivery of the event manager's events. Per Apple's open-source libdispatch (`event/event_kevent.c`):

- libdispatch registers its manager wakeup (EVFILT_USER ident 1) on the workq kqueue with `qos = _PTHREAD_PRIORITY_EVENT_MANAGER_FLAG`;
- it pokes that knote with `NOTE_TRIGGER` and qos 0;
- only a thread started as the event manager (`WQ_FLAG_THREAD_EVENT_MANAGER`, libpthread) drains the manager queue, and that drain is
  what programs the EVFILT_TIMER knotes.

dxrun went wrong in two places:

- the trigger overwrote the knote's qos with 0;
- the wakeup went to a plain kevent thread (upcall flags 0x2c4004), which drops a manager event.

So no timer knote was ever registered.

The fix, in `dxrun/kevent.c` and `dxrun/thread.c`, follows XNU's kqworkq:

- a change without EV_ADD keeps the knote's qos;
- `dx_kq_take_events` hands knotes with the event-manager qos to a separate thread request, which starts with `WQ_FLAG_THREAD_EVENT_MANAGER`.

After the fix all six timer cases fire, and the RealityKit load completes with nothing else changed.

## 5. Other dxrun changes

- `dxrun/thread.c` `uw_get`: the ulock table now searches the whole probe chain for the address before it takes a free slot. Before
  this, one address could get two entries, which split the waiter counts and could lose an `os_unfair_lock` wake. This was seen while
  the load hung (malloc and `__cxa_guard` waiters), before the timer cause was found.
- `dxrun/trap.c`: `DXRUN_BT=N` writes each backtrace as one line, `dxrun: bt of N [tid] arg0 arg1: lr ...`, so that lines from
  concurrent threads stay whole. `DXRUN_BT=-N` does the same for Mach trap -N.
- Regression checks with this row's dxrun:
  - realitytool compile (inix-680 recipe, xros) still gives `EQ=16 EQ-VERSION=13`, 0 DIFF;
  - actool compiles `examples/asset-fixtures/macos.xcassets`;
  - the loader without softmtl still traps as before.

## 6. Running it

The loader is built under dxrun as in inix-680 section 6. The inputs are the dxrun realitytool output `artifacts/inix-680/dxrun-xros.reality`
(as `Scene.reality`) and `scripts/reality/usdz.py pack Scene.usdz examples/visionos-lab/Assets.rkassets/Scene.usda`
(sha1 928ab2b1222b1a8ac9386e6035778d453bc12da2, byte-equal to the workflow's pack).

    DYLD_INSERT_LIBRARIES=/var/tmp/inix-692/softmtl.dylib DXRUN=$DX DXROOT=$ROOT \
      sh scripts/darwinuser/run.sh 200 $W/loader $W/Scene.usdz $W/Scene.reality > dxrun-load.txt 2>&1
    python3 -I scripts/reality/reality692.py compare dxrun-load.txt docs/research/evidence/inix-249-oracle.txt

The compare classes each load EQ or DIFF on its entity lines: name, type, model
flag and extents, in order. The loaded path is compared by file name. The noise lines of both sides (`softmtl:`, `oslog`, `dxrun:`,
`IOServiceMatchingfailed`) are dropped. `reality692.py selftest` checks:

- the oracle against itself;
- the committed capture (EQ for both loads);
- the capture without a device (DIFF);
- six mutations (extents, model flag, entity type, a missing entity, a load error, a missing load), each of which must be DIFF.

New manifest cells: `reality-dxrun692-selftest` and `reality-dxrun692-compare` (offline, on the committed capture).

## 7. Coverage of reality-oracle.yml

| reality-oracle.yml check | Linux cell | status |
|---|---|---|
| realitytool compile | `reality-dxrun680-compare`, `reality-dxrun680-selftest` | covered (inix-680; Xcode 27, Xcode 26 gap in its section 5) |
| `.reality` inspect | `reality680.py inspect`, `reality-dxrun680-selftest` | covered |
| USDZ pack | `scripts/reality/usdz.py`, `reality-usdz-selftest` | covered |
| RealityKit load | `reality-dxrun692-compare`, `reality-dxrun692-selftest` | covered: 2 EQ, 0 DIFF (this row) |

Every lane of the workflow now has a Linux run. `reality-oracle.yml` is deleted together with its `RETAINED` entry. The temporary
"Probe 692" step that this row added to it for the Mac runs goes with it.

## 8. Limits

- Compute dispatches and draws are not executed. The load reads geometry and bounds on the CPU, and the Mac run with softmtl shows that
  the dump does not depend on shader output. Anything that reads back GPU results (rendering, snapshots, GPU mesh generation) would need
  the 598 path behind softmtl.
- This is the macOS RealityKit of the root (Xcode 27 image), as on the Mac oracle. It is not a visionOS simulator.
- `Refresh rate of main display: unknown`, because there is no display (CGMainDisplayID is 0). The Mac logs 60. It does not change the load.
