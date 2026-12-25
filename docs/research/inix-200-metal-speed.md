# 4.INIX-200: make the Wine Metal compile faster and parallel

Verdict: pass. A `metal -c` through the 4.INIX-169 stand-in now takes 0.7 s warm and 2.2 s with a cold Wine session, down from 5.3 s in both cases. The 11 s of the 4.INIX-169 note was not Wine's start-up. Eight compiles take 0.9 s instead of 43 s. Every tool run is still in `unshare -U --map-user=UID -n`, and `e2e_metal.sh` still checks every logged command line for that. Nothing was loaded on Apple hardware.

Evidence (the conclusion text there quotes the final, loaded run): `docs/research/evidence/inix-200-evidence.json` (from `scripts/metal-wine/make_evidence_200.py`), timings `docs/research/artifacts/inix-200/bench-before.json` and `bench-after.json`, the e2e log beside them. Timings come from `scripts/metal-wine/bench_200.py`. The code of 4.INIX-169 produced `bench-before.json`; that code no longer exists, so it is committed, not re-run.

## 1. What the time was

<ci-node> is shared, so every figure has the load average at the time: before 35.8 to 62.0, after 29.1 to 46.4 (1, 5 and 15 minute averages in the JSON files; the evidence run, which the committed `bench-after.json` is from, started at 42.1). The Wine used is Kron4ek 11.19, the tools are Metal 32023.850, and the prefix is a private copy of the verified cache. Eight files means eight copies of `examples/metal-pipeline/Shaders.metal` with unique function names. Medians of two or three repetitions.

The load moves a lot while a run is going. The committed `bench-after.json` is the last evidence run and was the worst: the load rose from 32 to 84 during it, and it gives 1.3 s warm, 3.7 s cold, 2.1 s for eight in parallel. Three earlier runs of the same code, at a load of 29 to 55 that fell slightly during the run (not committed, same bench), gave 0.72 to 0.75 s warm, 2.2 s cold, 0.87 to 0.94 s for eight in parallel and 0.73 to 0.75 s after a pause with the keep-alive. The tables below use those three runs; the committed file shows the same ratios on a busier host (serial eight 6.0 s, parallel 2.1 s, before 43 s).

| Step | Time | How measured |
|---|---|---|
| `metal.exe -c` on one file, Wine session already up | 0.7 s | shell, `unshare -U -n wine metal.exe -c ...`, back to back |
| same, no Wine session yet | 2.2 s | shell, 6 s pause between calls |
| the session start: `wineboot --init`, `services.exe`, `rpcss`, `plugplay` | about 1.6 s | `WINEDEBUG=+process`, and `wine cmd /c exit` takes 1.75 s cold and 0.2 s warm |
| `metal.exe --version` (load of the front end, no compile) | 0.35 s warm | shell |
| first call on a cold page cache | 7.4 s | one observation; the 1.8 GB unpack is read from disk once |
| a call through the stand-in with Python `capture_output` | 5.3 to 5.4 s | `bench-before.json`, and a direct comparison below |

The extra 3 s was a pipe. The first client of a Wine server starts `services.exe` and the other session processes, and they inherit the stand-in's stdout and stderr pipes. `subprocess.run(capture_output=True)` reads until end of file, so it returned only when Wine's server exited, 3 s after the last client. Swift Build waits on the same pipes. Writing the tool's output to a temporary file removes the wait: on a cold session the same command took 5.43 s and 5.32 s with a pipe and 2.26 s and 2.25 s with a file (two runs each, load 54, one-off script in the work folder, not committed). With a kept-alive server the pipe would have been held for the whole keep-alive time (22 s per call in a first try), so the file is a precondition for the rest. With the old code, calls on a warm session did not get faster either (5.3 s), as the table shows.

There is no cold-start cost for the Metal front end beyond that: a 0.7 s compile includes the load of `metal.exe` and the compile itself.

## 2. What changed

| Change | Effect |
|---|---|
| tool output goes to a file, stdin is `/dev/null` (`toolchain.run_tool`) | 5.3 s to 2.2 s cold, 5.3 s to 0.7 s warm |
| the per-prefix `run.lock` for tool runs is gone | eight parallel compiles take 0.9 s, serial 5.8 s. The lock only ever protected the prefix creation, which keeps `<sha>.lock`. Parallel runs share one prefix and one Wine server. Sixteen at once from a cold server worked, and eight gave byte-identical libraries every time |
| `INIX_METAL_KEEPALIVE` (default 20 s): `wineserver -p20` in the same offline namespace before each tool run | a call after a pause of 6 s takes 0.75 s instead of 2.3 s. The server exits on its own 20 s after the last client. `0` leaves Wine's own 3 s |
| `pipeline.build_library` compiles its files in parallel (8 threads) | eight files plus link: 55.3 s before, 1.5 s after |

A per-call copy of the prefix, the first idea of the row, is not needed and was measured as too dear: the prefix has 3 133 files and a copy took 42 s under `IOWeight=10`. A shared prefix with a shared Wine server is what Wine is built for. The tools run in their own offline namespaces; only the server, which does not start the tools, was created in one, and it is created in `unshare -U -n` too.

The offline guarantee is unchanged: every tool run, and now the server start, is `unshare -U --map-user=UID -n timeout N ...`. The server is a unix-socket peer of the clients, which works across the namespaces; the network is not involved.

## 3. Batching

Clang takes several inputs for `-c` (`metal -c -target T a.metal b.metal ...` writes `a.air`, `b.air` and `.d` files to the working directory). Eight files in one run took 4.3 to 5.1 s, against 5.8 s one by one and 0.9 s in parallel, so batching saves only the process start (about 0.17 s a file) and gives up the parallelism. It also does not apply to Swift Build, which runs one `metal -c X.metal -o X.air -MF X.dat` command per file; the stand-in cannot merge commands of separate tasks. Nothing batches. The figure is in `bench-after.json` as `batch_one_run_s`.

## 4. Swift Build

`e2e_metal.sh` has a new leg: an iOS app target with eight shaders (24 functions), built with `swbuild`, and asserted with `pipeline_assert.py --exact`. It built in 47 s after and 60 s before (single runs, load 33 to 35). The eight compiles now start together (a one-second poll saw eight launchers at once), so the target's Metal work is a few seconds. The rest of the 47 s is Swift Build's other tasks, which were not changed and were not profiled here; the serial Metal calls before probably overlapped with them in part, which would explain why the whole build fell by less than the Metal work did.

## 5. Checks

- `standin_selftest.py` (offline, in the runner manifest): the keep-alive server is started next to Wine in the offline wrapper and not at all with `INIX_METAL_KEEPALIVE=0`, and two tool runs on one prefix overlap (a fake Wine succeeds only if the other compile is running at the same time; with the old lock it fails, checked on a mutated copy).
- `e2e_metal.sh` with the verified cache and no installer: five platforms through Swift Build, the eight-shader target, the four negatives, the direct route for five platforms, and `all 38 wine runs offline ok`.

## 6. Gaps

- The SwiftPM legs of `e2e_metal.sh` were skipped (`SWIFT_BUILD_BIN`): the patched swift-build binary of 3.INIX-078 is no longer on the host. They use the same stand-in and the same `run_tool`.
- With an installer given (`INIX_METAL_INSTALLER`), `find_installer` hashes the whole installer on every call. The installer is gone, so this was not measured; with the cache alone it costs nothing. A memo keyed by size and mtime would fix it when someone passes an installer again.
- The page-cache cold figure (7.4 s) is one observation, not a median; it cannot be repeated without dropping the page cache.
- The Wine server stays up for `INIX_METAL_KEEPALIVE` seconds after the last compile, as a background process of the user. It holds no pipe of the caller.
