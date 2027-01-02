# Accessibility tree of any app (14.INIX-923)

`sim-ui ui describe-all` first read the tree that ScreenProbe prints itself (14.INIX-811). consumer apps print no tree. idb gets the tree from outside the app:
CoreSimulator asks the simulator's translator (AXPTranslator) for the frontmost application.

## What iNIX does

- The CoreSimulatorBridge stand-in loads AccessibilityPlatformTranslation and asks `AXPTranslator` for the frontmost application.
- Run 48500478524 found no tree in check 1e. The iOS 27.0 runtime (24A434) has the frontmost selector. It lacks `macPlatformElementFromTranslation:`.
- The iOS translator resolves requests through `processTranslatorRequest:`. Its `createPlatformElementFromTranslationObject:` returns an AXUIElement reference.
- The bridge wraps this reference with `AXElement`. It reads the remote app and its children, then writes their attributes and trait masks.
- If the focus query returns no app, the bridge asks AXRuntime for the PID from its FrontBoard launch reply.
- The bridge can use the Mac converter when the native iOS methods are absent. An unsupported method or an invalid reply gives a JSON error.
- A file `ctl/ax.dump` in the device's control folder makes it write `ctl/ax.dump.done`. `sim-launch --springboard --ax-translator SECONDS` also makes it ask once, that long after the open.
- Capped-scope traversal (`mo-9i927c`): large system apps such as Settings (`com.apple.Preferences`) may exceed the default caps (not yet measured on a live device). Pass `--ax-max-depth N` (`1..64`, default `40`, env `INIX_BRIDGE_AX_MAX_DEPTH`) and `--ax-max-nodes N` (`1..10000`, default `5000`, env `INIX_BRIDGE_AX_MAX_NODES`) to `sim-launch --springboard --ax-translator`. The bridge records exact traversal counts and truncation reasons (`scope.truncated`, `scope.truncationReasons`: `max_depth` and/or `max_nodes`) in the reply instead of silently dropping subtrees.
- The reply is JSON (`scripts/darwinuser/sim_axt.py` has the shape). `sim_axt.py` maps it to idb's element JSON and enforces the same depth/node bounds offline (`apply_scope`, `traverse_tree`, `describe_scoped`). The type is the role without `AX`.
- `sim-ui ui describe-all --translator FILE` reads a reply. Add `--max-depth N` and `--max-nodes N` to scope the query, `--with-scope` to return the `scope` envelope alongside the elements, and `--fail-on-truncated` to fail closed with exit 1 if the tree was truncated upstream or locally (or if scope metadata is missing). Without `--fail-on-truncated`, `describe-all` and `describe-point` keep stdout in idb shape and write a single-line truncation warning to stderr. A device with no app dump in its launch logs uses `Logs/ctl/ax.dump.done`. A device with a dump keeps using the dump.

## SpringBoard check 1e

ScreenProbe requests a fresh reply after its accessibility controls are ready. It keeps the controls on screen until it sees the reply or 30 seconds pass.
The CI SpringBoard lane sets `SB865_AX_PROBE=1` to report how the live bridge reply compares with the Mac idb list.
Set `SB865_AX_ENFORCE=1` to run the probe and fail the lane if the reply is missing, invalid or different.
Without either flag, ScreenProbe removes the controls immediately after the in-app dump.

## Verification

Build and run the selector self-test in the iOS simulator environment. Use a task working directory for `OUT`.

```sh
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" \
  -fuse-ld=lld -fobjc-arc -framework Foundation -framework CoreServices \
  -o "$OUT/simbridge-selftest" scripts/darwinuser/simbridge/selftest.m
"$INIX_SIM_RUN" 30 "$OUT/simbridge-selftest"
python3 scripts/darwinuser/sim_ui.py self-test
```

The reply fixture in `docs/research/artifacts/inix-923/` uses data from the Mac idb list in 14.780.
The `mo-9i927c` capped-scope additions in `simbridge.m` and `selftest.m` have not yet been compiled or run on a live iOS simulator or compared against a live Mac `idb` run.
Use SpringBoard check 1e to compare a live ScreenProbe reply. Use the same CLI for the consumer apps.
