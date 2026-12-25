# 4.INIX-563: Icon Composer layer passes (translucency and shadow), copy capture

Date 2026-10-30, section 7 2026-11-04, section 8 2026-11-06. Sections 7 and 8 record the CPU model and the first Metal runs. Section 10 verifies the live Metal passes. The car's render tree is now captured on Linux, from Apple's own agent under dxrun (section 8); the layer model below is fitted to the cars of the white-square probes (runs 40990042371 Xcode 26, 40990045785 Xcode 27) and checked on the others.

## 1. Gaps first

1. **Lit layer edge and specular not modelled** (measured and refused: section 7). Every glass layer has an 8 px band at its edge (square: x = 256..263 are 222..206 where the model gives the translucent mix, x = 264..271 are pure 255; top edge 22 levels darker than the mix), and the disc's equivalent ring starts about 24 px inside the half-alpha contour. This is where the remaining error is (`sq-base` max 95; `sq-transl1` max 202).
2. **Capture by copying Xcode.app (runs 40989980178 Xcode 26, 40989983358 Xcode 27): cancelled by the job time limit, not superseded.** Both had started the `copy` probe (output is only printed at the end of the step) and ran 1.5 h (26: 02:08 to 03:40) and 1.5 h after starting (27: cancelled 05:38) with no result, i.e. the `ditto` of the 40 GB app onto the VM disk did not finish within the 90 minute limit of the job (`timeout-minutes: 90`). Re-queued once with a 50 minute limit on the `ditto` that prints how much was copied: runs 41011876608 (Xcode 26) and 41011879477 (Xcode 27).
3. Dither (device noise texture) still only in the tables (Xcode 27 exact stays at 0.22 to 0.56 for layered pictures because of it).
4. Only translucency 0 (`sq-transloff`), 0.5 and 1.0 (`sq-transl1`) were measured, the ramp between is interpolated linearly; shadow kind `layer-color` is not modelled (composited without shadow); shadow opacity scaling beyond 0.5 is assumed linear (`sq-shadowlayer` has opacity 0.5).

## 2. The layer model (`rbcpu.compose_layers`, used by `iconcar.render` for the light picture of both Xcodes)

Measured on the white square (`sq-*` probes) and checked on the coloured disc of `two-layers`:

- **Blending in the encoded sRGB values.** The P3-encoded blend, which fitted the white square, misses the coloured disc by 4 to 7 levels (rms 4.4/3.1/7.3 for R/G/B against 2.0/2.4/2.7 for sRGB), so sRGB it is.
- **Translucency** (glass layers only; `glass: false` leaves the layer pure): a glass layer shows the background through it with weight `f(r)`, `r` the row within the layer's own box (512 rows of 512). `f` for translucency 0.5 starts at 0 near the top (the top 15 percent is opaque), grows to 0.43 at the bottom; for 1.0 to 1.03 (more than 1: the glass also darkens); both tables are in `rbcpu_layers.json`, linear in the value in between, 0 for `transl-off`. The same table fits Xcode 26 and 27 (Xcode 27 differs in the default value only: 0.3 against 0.5).
- **Shadow** (neutral kind): the layer alpha times the luminance of its colour (0.2126, 0.7152, 0.0722; the disc casts about half the shadow of the white square), moved by 16 px right and down, blurred with a Gaussian of sigma 20, subtracted from the picture (8 levels at opacity 0.5 in Xcode 26, 10 in Xcode 27; subtractive, equal in all channels).

## 3. Gate: light pictures, exact / within one / rms / max

`table` = 4.INIX-509 tables, plain layers; `main` = rim model of 4.INIX-542 (Xcode 26), plain layers; `now` = this branch (`eval_render_542.py DIR PROBE...` prints the three blocks; dark and tinted are unchanged by this row and by design not modelled).

Xcode 26:

- base: main 0.9371/0.9969/0.872/52, now 0.9375/0.9974/0.597/50
- blur: main 0.9371/0.9969/0.869/52, now 0.9375/0.9974/0.599/50
- fillonly-blue: main 0.9439/0.9985/0.258/11, now 0.9439/0.9985/0.258/11
- glass-off: main 0.9375/0.9974/0.276/11, now 0.9380/0.9978/0.273/11
- shadow-none: main 0.9435/0.9981/0.860/52, now 0.9435/0.9981/0.591/49
- sq-base: main 0.6305/0.7249/26.320/104, now 0.6433/0.8363/4.150/95
- sq-blackfill: main 0.7653/0.7811/29.809/118, now 0.8072/0.8910/4.446/104
- sq-combined: main 0.6305/0.7249/26.320/104, now 0.6433/0.8363/4.150/95
- sq-glassoff: main 0.8490/0.9420/1.293/11, now 0.8530/0.9633/0.605/11
- sq-opacity5: main 0.6140/0.7189/13.881/83, now 0.6249/0.8172/5.473/92
- sq-red: main 0.5990/0.6920/21.911/125, now 0.6058/0.7386/7.991/115
- sq-shadowlayer: main 0.7261/0.7825/24.877/98, now 0.7523/0.8994/4.039/94
- sq-shadownone: main 0.7261/0.7825/24.877/98, now 0.7523/0.8994/4.039/94
- sq-speculoff: main 0.5990/0.7008/28.043/110, now 0.6129/0.8277/4.825/56
- sq-transl1: main 0.6080/0.7032/68.240/230, now 0.6132/0.7425/12.430/202
- sq-transloff: main 0.8490/0.9420/1.293/11, now 0.8530/0.9633/0.605/11
- sq-whitefill: main 0.8044/0.8680/1.484/10, now 0.7976/0.9309/0.740/4
- transl-off: main 0.9375/0.9974/0.276/11, now 0.9380/0.9978/0.273/11
- two-groups: main 0.7007/0.7853/17.097/111, now 0.7041/0.8273/6.175/110
- two-layers: main 0.7007/0.7853/17.092/111, now 0.7041/0.8281/6.212/110

Xcode 27:

- base: main 0.3201/0.9767/2.393/71, now 0.3206/0.9782/2.147/69
- blur: main 0.3201/0.9767/2.390/70, now 0.3206/0.9782/2.146/68
- fillonly-blue: main 0.3218/0.9788/2.012/33, now 0.3218/0.9788/2.012/33
- glass-off: main 0.3205/0.9773/2.013/33, now 0.3210/0.9787/2.012/33
- shadow-none: main 0.3217/0.9784/2.388/70, now 0.3216/0.9784/2.145/68
- sq-base: main 0.2381/0.7092/26.875/104, now 0.2615/0.8526/5.631/95
- sq-blackfill: main 0.5067/0.7817/30.396/117, now 0.5561/0.8962/5.842/96
- sq-combined: main 0.2381/0.7092/26.875/104, now 0.2615/0.8526/5.631/95
- sq-glassoff: main 0.3971/0.9250/2.362/33, now 0.4022/0.9577/2.013/33
- sq-opacity5: main 0.2200/0.7006/14.392/83, now 0.2420/0.8518/6.369/90
- sq-red: main 0.2156/0.6750/22.696/130, now 0.2238/0.7314/9.307/120
- sq-shadowlayer: main 0.2622/0.7662/25.426/99, now 0.2719/0.8756/5.490/94
- sq-shadownone: main 0.2633/0.7666/25.419/99, now 0.2730/0.8759/5.489/94
- sq-speculoff: main 0.2318/0.7004/27.541/104, now 0.2590/0.8491/5.511/74
- sq-transl1: main 0.2221/0.6857/69.119/231, now 0.2271/0.7266/13.559/193
- sq-transloff: main 0.3971/0.9250/2.362/33, now 0.4022/0.9577/2.013/33
- sq-whitefill: main 0.4494/0.8651/1.636/11, now 0.4504/0.9261/1.016/5
- transl-off: main 0.3204/0.9771/2.014/33, now 0.3209/0.9786/2.012/33
- two-groups: main 0.2472/0.7733/17.494/118, now 0.2527/0.8257/7.271/117
- two-layers: main 0.2472/0.7733/17.501/118, now 0.2528/0.8267/7.339/117

Two-layers (the 70.1 percent gate) is 0.7041 exact on Xcode 26 (main 0.7007), within one level 0.8281 (main 0.7853, table 0.7834), rms 6.2 (17.1); on Xcode 27 0.2528 (0.2472), within one 0.8267 (0.7733), rms 7.3 (17.5). Nothing is worse than main in within one, rms or max; the exceptions in exact: `sq-whitefill` on Xcode 26 0.8044 to 0.7976 (within one 0.868 to 0.931, rms 1.48 to 0.74). The Xcode 26 exact figures of the layerless rows (`fillonly-blue` 0.9439) are the rim model's; against the older tables-only baseline (exact 0.044 there because the interior was one level off) they are the main-column gain.


## 4. 4.INIX-563b: capture line stopped; lit edge band; shadow retuned

**Copy-of-Xcode capture (runs 40989980178, 40989983358, 41011876608, 41011879477, 41048976096, 41048980753): not viable, stopped.**
- 40989980178 and 40989983358 started the probe and were cancelled at the 90 minute job limit (no output: the step prints only at its end).
- 41011876608 and 41011879477 never ran the probe: `actions/checkout` failed (`git fetch ... +refs/heads/inix-563*` exit 1, three tries) after the branch `inix-563` was merged and deleted. Infrastructure, not the copy.
- 41048976096 (Xcode 26, branch inix-563b, with a 50 minute cap on `ditto` and a discovery prelude) was again cancelled at the 90 minute limit with an orphaned `actool` (pid 2315) and no output. 41048980753 (Xcode 27) was cancelled by me after the Xcode 26 result. So a full copy of the 40 GB Xcode.app plus one actool run does not fit the job, and I could not see which of the two steps took the time, because a cancelled job loses the buffered output.
- **Partial copy: not tried.** The shim run (40982722032, 40982725336) showed that ibtoold starts the agent from the real path `/Volumes/Xcode/Xcode.app/...` although DEVELOPER_DIR pointed at a symlink shadow; which binary decides that path, and so what a partial copy would have to contain, is unknown, because the discovery prelude of the cancelled runs printed nothing. `probe_542.py discover` (no copy; real path of actool, its libraries, ibtoold and agent paths via ps and lsof while actool runs) was added and dispatched on both Xcodes (run ids in the PR description); the partial route is decided from its output. Environment routes are closed (curated agent environment, section c of inix-558).

**Shadow retuned** (white square on blue, white fill and the disc together): offset 16 px, sigma 20, depth 10 levels at opacity 0.5 (both Xcodes); layers smaller than 20 000 px of alpha (the 32 px glyph) throw no modelled shadow, the model overstated theirs.
**Lit edge band** (`rbcpu._edge_band`, rectangular glass layers only): from 8 px inside the edge a highlight falling to 0 at 20 px, +75 levels on the top and left edges and +16 on the bottom and right, added to all channels; for translucent layers of Xcode 27 (opacity below 1) the 2 px ring at 6 and 7 px is half-way the layer's own colour (`_edge_ring`). Non rectangular layers (the disc) and the glass highlight proper are still not modelled: `sq-transl1` max 204, `sq-base` max 63 (Xcode 26) / 95 (Xcode 27).

### Gate, light pictures, exact / within one / rms / max, main (after #581) -> this branch

Dark and tinted unchanged on both Xcodes; no picture is worse than main on any of the four numbers (the two regressions of #581, `sq-whitefill` exact on Xcode 27 and `base`/`glass-off` within one on Xcode 26, are gone).

Xcode 26 (light; exact/within1/rms/max, main -> now):

- base: 0.9371/0.9969/0.872/52 -> 0.9371/0.9969/0.583/49
- blur: 0.9371/0.9969/0.869/52 -> 0.9371/0.9969/0.585/49
- fillonly-blue: 0.9439/0.9985/0.258/11 -> 0.9439/0.9985/0.258/11
- glass-off: 0.9375/0.9974/0.276/11 -> 0.9375/0.9974/0.276/11
- shadow-none: 0.9435/0.9981/0.860/52 -> 0.9435/0.9981/0.577/49
- sq-base: 0.6305/0.7249/26.320/104 -> 0.6543/0.8752/3.362/63
- sq-blackfill: 0.7653/0.7811/29.809/118 -> 0.8219/0.9037/3.820/70
- sq-combined: 0.6305/0.7249/26.320/104 -> 0.6543/0.8752/3.362/63
- sq-glassoff: 0.8490/0.9420/1.293/11 -> 0.8532/0.9752/0.477/11
- sq-opacity5: 0.6140/0.7189/13.881/83 -> 0.6349/0.8708/2.013/45
- sq-red: 0.5990/0.6920/21.911/125 -> 0.6065/0.7402/4.251/52
- sq-shadowlayer: 0.7261/0.7825/24.877/98 -> 0.7560/0.9032/3.208/62
- sq-shadownone: 0.7261/0.7825/24.877/98 -> 0.7560/0.9032/3.208/62
- sq-speculoff: 0.5990/0.7008/28.043/110 -> 0.6227/0.8695/6.037/91
- sq-transl1: 0.6080/0.7032/68.240/230 -> 0.6127/0.7523/12.025/204
- sq-transloff: 0.8490/0.9420/1.293/11 -> 0.8532/0.9752/0.477/11
- sq-whitefill: 0.8044/0.8680/1.484/10 -> 0.8369/0.9504/0.697/4
- transl-off: 0.9375/0.9974/0.276/11 -> 0.9375/0.9974/0.276/11
- two-groups: 0.7007/0.7853/17.097/111 -> 0.7044/0.8346/6.195/111
- two-layers: 0.7007/0.7853/17.092/111 -> 0.7044/0.8365/6.230/111

Worse than main (any metric, any appearance): none

Xcode 27 (light; exact/within1/rms/max, main -> now):

- base: 0.3201/0.9767/2.393/71 -> 0.3201/0.9767/2.146/69
- blur: 0.3201/0.9767/2.390/70 -> 0.3201/0.9767/2.145/68
- fillonly-blue: 0.3218/0.9788/2.012/33 -> 0.3218/0.9788/2.012/33
- glass-off: 0.3205/0.9773/2.013/33 -> 0.3205/0.9773/2.013/33
- shadow-none: 0.3217/0.9784/2.388/70 -> 0.3216/0.9784/2.143/68
- sq-base: 0.2381/0.7092/26.875/104 -> 0.2641/0.8563/5.265/95
- sq-blackfill: 0.5067/0.7817/30.396/117 -> 0.5583/0.8993/5.588/96
- sq-combined: 0.2381/0.7092/26.875/104 -> 0.2641/0.8563/5.265/95
- sq-glassoff: 0.3971/0.9250/2.362/33 -> 0.4022/0.9577/2.013/33
- sq-opacity5: 0.2200/0.7006/14.392/83 -> 0.2421/0.8521/4.196/64
- sq-red: 0.2156/0.6750/22.696/130 -> 0.2238/0.7315/6.781/120
- sq-shadowlayer: 0.2622/0.7662/25.426/99 -> 0.2746/0.8794/5.072/94
- sq-shadownone: 0.2633/0.7666/25.419/99 -> 0.2757/0.8797/5.070/94
- sq-speculoff: 0.2318/0.7004/27.541/104 -> 0.2590/0.8493/6.464/84
- sq-transl1: 0.2221/0.6857/69.119/231 -> 0.2271/0.7267/13.193/193
- sq-transloff: 0.3971/0.9250/2.362/33 -> 0.4022/0.9577/2.013/33
- sq-whitefill: 0.4494/0.8651/1.636/11 -> 0.4589/0.9350/0.981/5
- transl-off: 0.3204/0.9771/2.014/33 -> 0.3204/0.9771/2.014/33
- two-groups: 0.2472/0.7733/17.494/118 -> 0.2527/0.8249/7.271/117
- two-layers: 0.2472/0.7733/17.501/118 -> 0.2528/0.8267/7.339/117

Worse than main (any metric, any appearance): none


## 5. 4.INIX-563c: what the discover runs show, for a Linux-only renderer (Mac retirement, INIX-596 arm64 Darwin user space, INIX-598 Metal on Linux)

Runs 41064041323 (Xcode 26.0, 17A324) and 41064047006 (Xcode 27.0, 27A266a), `probe_542.py discover`:

- **Process tree of one `actool --compile` of an `.icon`** (the thing a Linux user space must reproduce): `actool` (arm64 Mach-O, 92 KB) -> `Developer/usr/bin/ibtoold` -> the render agent. Xcode 26: `Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Overlays/AssetCatalogSimulatorAgent`, an iOS-simulator-platform binary that loads `dyld_sim` and the iOS 26.0 simulator runtime's `CoreGraphics`, `CoreSVG` and friends (`/Library/Developer/CoreSimulator/Volumes/iOS_23A343/.../iOS 26.0.simruntime/.../RuntimeRoot`), plus `AssetCatalogFoundation` and `AssetCatalogCocoaTouchFoundation` from Xcode. Xcode 27: `Developer/Library/Xcode/Agents/AssetCatalogAgent-AssetRuntime` (loads the AssetRuntime frameworks from `Platforms/iPhoneOS.platform/System/AssetRuntime`, via `DYLD_FRAMEWORK_PATH`) and, for `.icon` bundles, `Applications/Icon Composer.app/Contents/Executables/ictool` as a child of ibtoold (exports the intermediary only). No simulator device is booted in either (simctl: "No devices are booted").
- **The render therefore runs in an arm64 process with Metal (RenderBox -> the GPU) inside the agent.** For a Linux-only renderer there are two things to supply: the Darwin user space to run that agent (INIX-596) and a Metal implementation (INIX-598) that executes `rb.metallib` (109 functions) and IconRendering's `default.metallib` (14), whose display lists are the ones recorded in `docs/research/artifacts/inix-542` and whose pass kinds/formats are in `RB_PRINT_TASKS` (inix-542 doc). The hardware filter weights to reproduce are `round(frac x 256) / 256` (inix-558, both Xcodes, a paravirtual GPU), float16 arithmetic, and the device noise texture (dither), whose layout is not a small tile (inix-558 section d).
- **Capture:** all paths of the running binaries are the real `/Volumes/Xcode/Xcode.app/...` (ls/lsof; symlinked directories resolve to real paths, which is why the symlink-shadow run could not move the agent), the agent's environment is curated by ibtoold (no RB_*). Sizes: `Contents` is 3.4 GB by `du` (not 40 GB; the 24 GiB used on the 30 GiB volume is mostly compressed data that the earlier `ditto` had to expand, the likely reason it never finished). The partial tree (real copies of actool and ibtoold, a wrapper agent, symlinks for the rest, under 1 MB) is `probe_542.py partial`; its result is in section 6.


## 6. Partial-copy capture, result: no tree; capture closed (4.INIX-563d)

Runs 41099991898 / 41099996706 (first try) failed in the probe itself (`shutil.SameFileError`: the tree builder had linked `usr/bin/actool` back to the real file). Runs 41104054100 (Xcode 26) and 41104060458 (Xcode 27), the fixed probe, both ended with conclusion success because the step is `|| true`; their logs show:

1. **The wrapper agent was never built**: `clang ... ld: can't write output file .../Agents/AssetCatalogAgent-AssetRuntime` (and the `Overlays/AssetCatalogSimulatorAgent` of the second pass). Cause, in my tree builder: the directory chain of the agent crosses `Contents/Developer/Library` (or `Platforms`), which an earlier target had already made a symlink to the real directory, so the agent's parent directory was the read-only real one, not a directory of the copy. (Nothing was written to the Xcode volume: the build failed and the work directory was removed.) `wrapper.log` is empty and the `rb output` is 0 bytes in all four passes.
2. **`actool` of the copy started and then did nothing for 600 s** (killed by PID 1369 / 1786 by the probe's bound; `car=False`): `ps` shows only the `actool` process (path inside the copy, as intended), no `ibtoold` child and no agent. The copies of `actool` and `ibtoold` keep their signatures (`codesign -dv`: Identifier com.apple.actool / com.apple.ibtool, TeamIdentifier 59GAB85EFG, flags `0x2000(library-validation)`, hashes embedded), so a signature refusal would have killed the process, not hung it; why it waits (a lookup of ibtoold or of the agent path that fails inside the copy and retries, or a lock) is not shown by the log. Both Xcodes behave the same.

**Verdict.** No tree was captured and none of the capture routes (environment, wrapper in a shadow tree, full copy, partial copy) produced one; the last route failed on two defects of mine plus an unexplained hang, so it is not proven impossible, but each attempt costs a 10 to 90 minute Mac job and the Mac is being retired, so capture is closed here. For the Linux-only renderer the data to use are what is in the repository: the ictool display lists (`docs/research/artifacts/inix-542`), the shader disassembly (inix-509), the per-pixel tables and the fitted layer model (`rbcpu.py`, `rbcpu_layers.json`), and the sections 5 above: the renderer is reproduced by running the real agent on the Darwin user space (INIX-596) with Metal on Linux (INIX-598), where RB_PRINT_TREE can simply be set in the environment, since there the agent's environment is ours. If a later Mac job is wanted anyway, the two fixes are: make every directory on the agent's chain a real directory (replace a link on the chain before descending) and run `actool` with `DYLD_PRINT_LIBRARIES=1` and `sample` for the hang.

## 7. 7.INIX-563e: Linux capture under dxrun, the specular pass measured, remaining passes refused

**Capture on Linux (INIX-596 dxrun, Xcode 27.0 root with Icon Composer.app).** `actool --compile` of `sq-base` now runs actool -> ibtoold -> `ictool` (export) under dxrun. Two dxrun defects were in the way and are fixed here:

1. `fcntl(F_GETNOSIGPIPE)` (cmd 74) wrote 0 through `arg` as if it were a pointer; XNU answers in the return value. ibtoold's dispatch workers call it with a non-pointer `arg` and faulted inside dxrun (`do_fcntl`, pc in dxrun's own segment at 0x5000_0000_0000, which looked like a Darwin pc). `bsd.c` now returns 0.
2. ibtoold builds its agents' environment from scratch, so RB_* never reached them. `DXRUN_CHILD_ENV=NAME=VALUE;...` (up to 32 entries) is added to the environment of every Darwin child that lacks NAME (`main.c`, `spawn.c`). Not yet proven at the render agent, since the run stops before it.

The run then stops at the next step: ictool's renderer `icrtool` exits 1 with "The file “AppIcon.icon” couldn’t be opened." (ictool itself then dies of SIGPIPE, actool reports "Icon export exited with status 0, signal 13"). The trace shows icrtool asking for the bundle's resource values (getattrlist with the resource-value attribute set), probing `Contents/PkgInfo` and reading `com.apple.launchservices` and `com.apple.coreservicesstore` preferences, never reading `icon.json`. That is a LaunchServices type lookup of the `.icon` package (`com.apple.iconcomposer.icon`, declared in Icon Composer.app's Info.plist), and dxrun has no `lsd` and no LaunchServices database (the 622 broker routes Mach messages only). Supplying that service is runtime work (597 / 622), not a layer pass; until then neither ictool nor the `.icon` path of actool can render on Linux, and the car's tree stays uncaptured.

**The specular pass, measured exactly.** `sq-base` and `sq-speculoff` differ only in the group's `specular: false`, so car minus car is the specular pass of a 512 px white glass square (`artifacts/inix-563/specular-field.json`, per side and position along the edge):

- Xcode 26: a ring of 7 to 8 levels at d = 0..7 on every side, then the highlight from d = 8 falling to about 1 at d = 27; top 37 at d = 8, constant along the edge; bottom and right 27, constant; left rising along the edge from 40 (top) to 77 (bottom); 6 levels inside the left and bottom bands; 179276 pixels change.
- Xcode 27: no outer ring; the highlight occupies d = 6..17 and ends sharply; top 42, bottom and right 19 to 20, left 44 rising to 76; 24499 pixels change.

So the "lit edge band" of section 4 is the specular pass plus the glass's own dark edge, and `rbcpu.compose_layers` now applies the band only when the group's specular is on (`iconcar` passes the flag). Gate, light picture, before -> after: `sq-speculoff` Xcode 26 exact 0.6227 -> 0.6228, rms 6.04 -> 4.74, max 91 -> 56; Xcode 27 rms 6.46 -> 5.51, max 84 -> 74; every other probe unchanged (their specular is on).

**Why the remaining passes are refused, each.**

- *Specular / edge band as a table.* Using the measured edge of `sq-base` (car minus the model without band) as the band of every 512 px square: `sq-shadowlayer` rms 3.21 -> 0.84, max 62 -> 11, but `sq-red` 4.25 -> 7.31 (max 115) and `sq-opacity5` 2.01 -> 4.64. With the measured specular added and the dark edge scaled by the layer colour, `sq-red` is still rms 5.88. The red square's gain at d = 8 is 67 / 88 / 94 levels in R / G / B against 36 to 60 for white (white clips near 255), and the ratio to 255 minus the value differs per channel (0.86 / 0.42 / 0.47): the pass is the glass shader's colour-dependent highlight, not an additive or multiplicative field. A table fitted to one colour and one shape would be a guess on every other layer, so it is not shipped.
- *Edge band of non-rectangular layers (the disc).* Needs the same pass on a signed distance of the alpha; with the colour law unknown (above) there is nothing to carry over.
- *glassHighlight, glow (plus_lighter at alpha 0.03), the dark glass edge.* Known only as ictool's display list (Xcode 26, `artifacts/inix-542/ictool-tree-xcode26.txt`); their shader arithmetic is inside `rb.metallib`, which may not be disassembled here, and the car's own list was never captured (sections 4 to 6, and the LaunchServices stop above).
- *Dither / noise (plus_darker at alpha 0.05, Xcode 27 device noise).* Device texture, not a small tile (inix-558); keeps Xcode 27 exact at 0.22 to 0.56.
- *Shadow kind `layer-color`.* Unmeasured: no probe.

**What closes them.** LaunchServices type resolution (or the database) in the Darwin runtime, so ictool and the agent run under dxrun with `DXRUN_CHILD_ENV=RB_PRINT_TREE=1;RB_REDIRECT_OUTPUT=...`, and Metal on Linux (598) inside the agent; then the passes are the real renderer's output, byte-equal by construction, instead of a fit.



## 8. 7.INIX-563f: the real agent under dxrun, the car's display list captured; edge band and specular still refused

With 10.INIX-666 (lsd), 10.INIX-670 (memory entries) and 10.INIX-671 (psynch rwlocks) on main, `actool --compile` of a probe `.icon` runs end to end on Linux: lshost -> lsd, `lsregister -f "Icon Composer.app"`, then actool -> ibtoold -> ictool -> `AssetCatalogAgent-AssetRuntime` -> `Assets.car` (`scripts/darwinuser/icon563.sh`, about 150 to 185 s per probe, Xcode 27.0 root). `RB_PRINT_TREE=1` reaches the agent through `DXRUN_CHILD_ENV` and the agent prints its display lists on stderr (`RB_REDIRECT_OUTPUT` wrote nothing; not needed). Two changes to the run of 10.INIX-671 were needed, both in the set-up, not in dxrun: lsd now keeps its store under the per-user folder of the uid dxrun reports (`/var/folders/zz/zyxvpxvq6csfxvn_n00003x00000z8`, which must exist, or lsd throws in `systemContentDatabaseStoreFileURLWithUID:`), and it checks in five services before its first client, not six (`LSHOST_AFTER=5`, as live693).

**The car's display list (Xcode 27), for the first time** (`artifacts/inix-563/tree-sq-base.txt`, `tree-sq-speculoff.txt`, `tree-sq-red.txt`, `tree-two-layers.txt`; `rbtree563.py tree` folds the placeholder ids). Per glass layer, inside a `non-normal-blend` layer that ends in a `color-clamp` in linear Display P3:

- the layer image clipped by `simplifiedShapeAwareGradientMask(25.8, 0.5 1, 0.61 0.6, -409.6, 0.5, rect, image(distance field 1026 px))`;
- `glow(-42.38, 0, rgb(1, 1, 1), -409.6, 0.5, …)` at alpha 0.03, `plus_lighter`;
- **the specular pass: exactly two draws**, `glassHighlight(12, 6, -0.309017, 0, 0.8, -0.707107 -0.707107, rgb(1, 1, 1), -409.6, 0.5, …)` at alpha 0.300049 and `glassHighlight(12, 6, -1000, 0, 0.8, …)` at alpha 0.0800171, both `plus_lighter` over the whole 1024 px rect. `sq-speculoff` has neither, and nothing else in its list changes; this confirms section 7's car-minus-car field as the specular pass.
- the distance field itself is a separate RB pass (`distance (format 1) (edges 3) (distance 204.8 -204.8) (radius 4.94975)` over the layer alpha), and the shadow a `blur (radius 5.25)` at scale 0.234375.

`sq-red`'s two highlight draws have the same arguments as the white square's, `rgb(1, 1, 1)` included (`rbtree563.py selftest` checks it). So the highlight's input does not depend on the layer colour; the colour dependence measured in section 7 (67/88/94 levels on red against 36 to 60 on white) comes from where it is added (`plus_lighter` inside the linear-P3 group, then the clamp and the encode), and the field the shader draws is a function of the distance field that only `glassHighlight`'s own arithmetic gives. That arithmetic is in IconRendering's `default.metallib` and RenderBox's `rb.metallib`, which may only be executed here, not read.

**The picture of that run is not the Mac's** (`artifacts/inix-563/cg-vs-mac27.txt`, `rbtree563.py compare` against oracle run 40990045785): with no Metal device the agent renders with RenderBox's CoreGraphics back end (`render-cg`), which cannot run the custom shaders: the glass layer itself is missing (only its shadow is drawn), and even the layerless parts are only 20 to 28 percent exact (light rms 98.6 on `sq-base`). DIFF on all 9 pictures of `sq-base`, `sq-speculoff`, `sq-red`; nothing from it is used.

**Running the agent's Metal path on Linux (softmtl and mtlhost, 10.INIX-710/714) is the way to exact passes, and it stops early** (`artifacts/inix-563/metal-path.txt`). With `SOFTMTL`/`MTLHOST` set, the agent takes the Metal device (RADV) and RenderBox submits work, then the import fails with `-[__NSArrayM insertObject:atIndex:]: object cannot be nil` (actool: "Exception Raised during asset import (2)"). What is missing, by count:

1. `rb.metallib`: 17 of 109 functions translated. 60 refused for **`uint4` function constants** (air2spv takes scalar and 32-bit vector constants only; the runtime carries 4 bytes per constant), 24 `RB::stitch::*` and the IconRendering effects are **stitchable functions composed at run time** (`MTLFunctionStitchingGraph`; softmtl has no stitched libraries, the likely nil), 5 indirect calls.
2. IconRendering `default.metallib` (where `glassHighlight`, `glow`, `simplifiedShapeAwareGradientMask` live): 1 of 14 translated; stitchable parameters that are constant-space pointers, a texture or a `float3`, `fwidth` (f16) outside a fragment function, one spirv-val error (half vector `OpFAdd`).
3. softmtl bridge: write masks and blending on colour attachment 1 (RenderBox draws to two attachments), and pixel format 65 (`RG16Float`, RenderBox's drawable for the distance and blur passes).

After those, the passes' pixels also need Apple's half-precision and filtering arithmetic on RADV, which 10.INIX-717/719 are still closing for `rgba16Float`. None of it is a layer-model change; it is Metal-on-Linux work, and it overlaps 717 (in review) and 719, so it is not started here.

**Verdict per pass against the Mac (unchanged from section 7; the model in `rbcpu.py` is not changed by this section).** Blend, translucency, shadow: as #581 (model, measured, not byte-equal, in the gates above). Edge band: refused on every probe (rectangular glass layers get the section 4 band as before; the disc gets none). Specular: refused on every probe. Glow, dither: refused. WRONG: 0 (`compare_569` unchanged on both Xcodes).

**What closes them.** A Metal-on-Linux row with the list above: `uint4` function constants end to end (air2spv, softmtl wire, inixmtl spec constants), stitched libraries (`newLibraryWithStitchedDescriptor`) and visible-function calls, the IconRendering refusals, two-attachment write masks and `RG16Float` in softmtl; then `icon563.sh` with `SOFTMTL` gives the agent's own Metal render on Linux, to compare with the cars of runs 40990042371 / 40990045785 picture by picture. Until every picture is EQ the stand-in keeps its model and refusals.

Reproduce (Linux, no Mac):

```sh
sh scripts/darwinuser/build.sh $W/bin/dxrun; go build -o $W/bin/machbroker ./scripts/darwinuser/machbroker
clang --target=arm64-apple-macos15.0 -isysroot /var/tmp/inix-666/sdk -fuse-ld=lld -O1 -o $W/lshost scripts/darwinuser/fixtures/lshost.c
export DXRUN=$W/bin/dxrun DXROOT=/var/tmp/inix-563/root MACHBROKER=$W/bin/machbroker LSHOST=$W/lshost   # probes in $DXROOT<mac-home>/w563/p (make_icons_503.py)
timeout 1100 systemd-run --user --scope -q -p IOWeight=10 sh scripts/darwinuser/icon563.sh sq-base <mac-home>/w563/f/sq-base
python3 -I scripts/assets/rbtree563.py tree $DXROOT<mac-home>/w563/f/sq-base/stderr.txt
python3 -I scripts/assets/rbtree563.py compare --require-equal $DXROOT<mac-home>/w563/f/sq-base/Assets.car MAC/sq-base/car/Assets.car
# the Metal path: also SOFTMTL=softmtl.dylib (softmtl/build.sh) MTLHOST=mtlhost (softmtl/hostbuild.sh)
```

The comparison exits 0 when all three 1024 px appearances match byte for byte.
It exits 1 if a picture differs, is missing or has the wrong size.
Repeat the comparison for each probe and its matching Mac capture.

Run `python3 -I scripts/assets/rbtree563.py selftest` to check the captured passes and the comparison.
The capture checks cover the distance field, mask, glow and two specular draws.
They also verify that only the specular draws disappear from this pass sequence when specular is off.

## 9. Task 11.666 Pass 10 on Lavapipe

The FIFO probe uses Apple’s `clampedPlusL` and `RB::stitch::C1` from the iPhoneOS AssetRuntime libraries.
It links two stitch graphs into a test fragment stage that selects the output type and attachment with a `uint4` function constant.
A third draw calls the RenderBox function through a visible-function table.
The probe also links RenderBox’s `uber_fragment` with IconRendering’s `clampedPlusL_v1` through the host.
Each draw checks all 64 pixels of both attachments for exact half or unsigned integer values, including the pixels outside the scissor.
The expected blend uses the arithmetic in [the shader notes](inix-509-icon-render.md).

Set `W` to an absolute scratch directory and `VK_DRIVER_FILES` to the Lavapipe ICD JSON file.
Use LLVM with Apple AIR support, the SPIR-V tools, a C compiler, Vulkan headers and zlib.
Set `DXROOT` to a prepared Darwin root with Xcode 27.1 and its iPhoneOS AssetRuntime.

```sh
export INIX_MTL_TMPDIR="$W"
sh scripts/darwinuser/softmtl/hostbuild.sh "$W/mtlhost"
cc -std=c11 -D_POSIX_C_SOURCE=200809L -O2 -fPIC -shared -pthread \
  -o "$W/bridge717.so" scripts/darwinuser/softmtl/bridge.c
X="$DXROOT/Applications/Xcode_27.1.app/Contents"
F="$X/Developer/Platforms/iPhoneOS.platform/System/AssetRuntime/System/Library/PrivateFrameworks"
python3 -IB scripts/metal-linux/bridge717.py icon "$W" \
  "$F/IconRendering.framework/Versions/A/Resources/default.metallib" \
  "$F/RenderBox.framework/Versions/A/Resources/default.metallib"
```

For the live gate, use the root and tools from section 8.
Include Xcode’s `Developer/Library/Frameworks`, Icon Composer and both the macOS and iPhoneOS AssetRuntime trees.
Set `MACOS_SDK` to the macOS SDK path.
Use a short, absolute `TMPDIR` so the broker’s Unix socket path fits Linux’s 108-byte limit.
The pixel comparison uses NumPy and the repository’s LZFSE decoder setup.

```sh
export DXROOT_APP=Xcode_27.1.app
sh scripts/darwinuser/build.sh "$W/dxrun"
CGO_ENABLED=0 go build -o "$W/machbroker" ./scripts/darwinuser/machbroker
clang --target=arm64-apple-macos15.0 -isysroot "$MACOS_SDK" -fuse-ld=lld \
  -O1 -o "$W/lshost" scripts/darwinuser/fixtures/lshost.c
sh scripts/darwinuser/softmtl/build.sh "$MACOS_SDK" "$W/softmtl.dylib"
export DXRUN="$W/dxrun" MACHBROKER="$W/machbroker" LSHOST="$W/lshost"
export SOFTMTL="$W/softmtl.dylib" MTLHOST="$W/mtlhost"
export ICON563_MAC_CAR="$PWD/examples/asset-oracle-xcode27/ios-whole-iconcomposer/car/Assets.car"
mkdir -p "$DXROOT<mac-home>/w563/p/fixture"
cp -R examples/asset-fixtures/icon/AppIcon.icon "$DXROOT<mac-home>/w563/p/fixture/"
sh scripts/darwinuser/icon563.sh fixture <mac-home>/w563/pass10 900
```

The gate requires completed Lavapipe draws and exact pixels for all three 1024 px appearances.
See `mtlhost.log`, `stderr.txt` and `pixels.txt` in the output directory.
Use a new output path for each run.

The live run used the available Darwin root with Xcode 27.1.
It exited with code 1 after 65 seconds.
`ibtoold` reported `Loading a plug-in failed` during IDE initialisation.
`mtlhost` started on Lavapipe and recorded zero draws.
The run produced no CAR. The Mac pixel comparison remains open.

The comparator decoded all three appearances in the committed Xcode 27.0 CAR.
Its comparison self-test passed.

### Pass 11. Xcode 27.1 first-launch frameworks

The Cocoa Touch Interface Builder plug-in requires the CoreSimulator image under `/Library/Developer/PrivateFrameworks`.
The sparse root contained CoreSimulator platform resources but lacked the image.
After CoreSimulator loaded, CoreDevice failed to find MobileDevice under `/System/Library/PrivateFrameworks`.

For Xcode 27.1, put `XcodeSystemResources.pkg` and `MobileDevice.pkg` from the matching Xcode app in its `Contents/Resources/Packages` directory inside the writable root.
`icon563.sh` uses `bsdtar` to stage the framework payloads before the fixture starts.

The live fixture passed IDE plug-in initialisation and launched AssetCatalogAgent.
The Metal bridge completed 12 draws on Lavapipe.
It reported an unresolved visible function, `custom_fn.MTL_VISIBLE_FN_REF`, and rejected texture pixel format 1.
Asset import failed and actool exited with code 1 after 107 seconds.
The run produced no CAR for the Mac pixel comparison.

### Pass 16. Whole iOS catalogue fixture

Copy `ios.xcassets` into the Darwin root and pass its Darwin path after the timeout.
The launcher passes the catalogue and `AppIcon.icon` to the same `actool` invocation.

```sh
cp -R examples/asset-fixtures/ios.xcassets "$DXROOT<mac-home>/w563/"
ICON563_MAC_CAR= sh scripts/darwinuser/icon563.sh fixture <mac-home>/w563/whole 360 <mac-home>/w563/ios.xcassets
```

The Xcode 27.1 agent completed 146 draws on Lavapipe and exported 100 renditions.
All 100 match the keys, layouts, formats and dimensions of the Xcode 27.0 Mac oracle.
The 80 catalogue renditions and 14 icon renditions match byte for byte.
The six flattened icon renditions have identical alpha and differ in RGB.

| Output | Exact pixels | Within 1 level | Maximum channel error |
|---|---:|---:|---:|
| Light CAR, iPhone and iPad | 95.88680% | 99.86172% | 5 |
| Dark CAR, iPhone and iPad | 95.85962% | 99.97921% | 5 |
| Tinted CAR, iPhone and iPad | 99.87631% | 99.99752% | 6 |
| iPhone PNG | 97.31250% | 100.00000% | 1 |
| iPad PNG | 97.20395% | 100.00000% | 1 |

The parsed partial property lists match.
Every CAR error of five or more levels lies within the 32 by 32 glyph.
One-level errors also occur across the backgrounds.
The best possible per-channel lookup table on the final bytes corrects at most five light errors and ten dark errors.
With `INIX_AIR_CONTRACT=none`, one pixel per appearance changes by one level and both PNGs remain byte-identical to the default run.
The display list contains the full-frame dither pass, and the oracle records the final 8-bit pixels.
Identifying the cause requires a native Xcode 27.1 capture or matching intermediate render targets.

## 10. Task 11.665 live Metal verification

Use the prepared Xcode 27.1 root and Metal tools from section 9. Set
`IOSURF` to the file-backed dylib from `scripts/darwinuser/iosurf/build.sh --mac`.
Use the same icon bundle for the Linux run and the Mac reference.
The example uses the committed Xcode 27.0 Mac CAR.

```sh
export INIX_MTLHOST_TRACE=1
unset ICON563_MAC_CAR
sh scripts/darwinuser/icon563.sh fixture <mac-home>/w563/verify665
python3 -IB scripts/assets/rbtree563.py verify "$DXROOT<mac-home>/w563/verify665" \
  examples/asset-oracle-xcode27/ios-whole-iconcomposer/car/Assets.car \
  --specular on --max-error 8
```

The check requires completed Lavapipe draws and rejects CoreGraphics fallback or skipped GPU work.
It checks three render trees for the distance field, edge mask, glow and dither.
It expects two `plus_lighter` specular draws per appearance with `--specular on`.
For `sq-speculoff`, use `--specular off` and that probe's Mac CAR.

The comparison requires the default 1024 px iPhone rendition for light, dark and tinted.
Each RGBA channel of each pixel must meet the specified error limit on the 8-bit scale.
Use `--max-error 0` for exact pixels.

The fixture completed 146 draws in 72 batches on Lavapipe.
All six default iPhone and iPad CAR images met the eight-level limit.
Their maximum channel errors were 5 for light, 5 for dark and 6 for tinted.
Both exported PNGs had a maximum channel error of 1.

The square probe completed 149 draws with specular enabled and 143 with specular disabled.
Only the two `glassHighlight` draws per appearance disappeared from the checked pass sequence.
The light red-channel difference matched 551 of 680 committed Mac samples exactly.
It matched 679 of 680 within eight levels.
At left offset 470 and inward depth 6, the Linux difference was 59 and the Mac difference was 75.
Repeat the probe with matching Xcode builds to check this outlier.
