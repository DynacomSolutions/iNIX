# 4.INIX-558: Xcode 27 rim model, filter run, dither (first part)

Date 2026-10-30. Status: **partly done; the car's own render tree could not be captured, so the layer passes are not ported** (section c).

## (a) Xcode 27: ictool's generation 26 list

`rbcpu.py` `GENERATIONS[27]` (parameters in `rbcpu_27.json`, from `docs/research/artifacts/inix-542/ictool27-tree-gen26-fillonly.txt`): three conic strokes (width 44, inner distance 22, alphas 0.6, 0.4, 0.08), each one's alpha (coverage x 257 stop conic alpha) goes through a 65 stop gradient-effect curve (linear for these) to a colour (1.1, 1.1, 1.1 for the first two, 1.0 for the last), all `normal` blends in the encoded values. Against ictool 27's own PNG (gen 26, Default) the rim rms is 1.1 to 1.6 (the dither floor 0.9 to 1.5). The car of Xcode 27 follows it with the same rim radius 230.4 as Xcode 26 (corner rms 0.85 at c = 128; 266.24 gives 17).

Gate (`eval_render_542.py` with `INIX_ACTOOL_XCODE=27`): 256-level table, rim pixels, model against the table: exact 38 to 78 percent, within one level 96 to 99.8 percent for c = 64..250 (97 percent at c = 0 and 32, rms 2.7 and 2.4, largest 52 at the outermost corner pixels where the antialiasing of the clip differs). 500 fills x 6 points (before = table, after = model): within one level (512,0): 66.3 to 92.2 percent; (512,5) 96.6 to 96.3; (512,12) 97.9 to 97.0; (5,512) 94.5 to 86.0; interior points unchanged (the model has no dither, the interior is the table). Exact: 0.364 to 0.555 at (512,0) but 0.695 to 0.622, 0.615 to 0.511 and 0.581 to 0.414 elsewhere. **ColourPipeline 27 stays at 0.575: the missing piece is the dither noise, which the table carries, so `iconcar.render` keeps the tables for Xcode 27** (the model is available in `rbcpu`, mixed result, not used).

## (b) Filter run 40929461614 (Xcode 27 runner)

Same device ("Apple Paravirtual device") and same result as Xcode 26: 257 distinct weights, `round(frac x 256) / 256`, steps at sample 16, 48, 80, ... identical for r8Unorm, rgba8Unorm, rgba16Float and at another texel position; the 2D grid agrees with bilinear interpolation of 8 bit weights to 0.004 (about one weight step).

## (d) Dither in the car of Xcode 27

From the 256-level table (548 452 interior pixels, more than 30 px from the edge): the noise `out - in` is a per-pixel constant for inputs below about 190 (level 0: 16.6 percent of pixels are +1, none -1; level 128: -1 for 3 percent, +1 for 29 percent) and jittery above. It is not periodic: the match between a pixel and its neighbour 32, 64 or 256 px away is 0.78 to 0.80 at level 0 against 0.72 for independent pixels (0.68 against 0.59 at level 100), unlike ictool 26's PNG, which is exactly 32 px periodic. A per-cell offset model of a 32 px tile reaches 64 percent exact, below the 83 percent of no noise at all. So **no small tile fits the car's dither**; the noise is a device texture sampled at the pixel (size unknown, at least 512) and the table stays the carrier of it.

## (c) The car's render tree: why no environment route works

Runs 40971687551 / 40971691831 (`probe_542.py agents`) and 40982722032 / 40982725336 (`probe_542.py shim`), Xcode 26 and 27:

- `actool` starts `ictool DIR --export-build-intermediary fully-specialize-for iOS TMP` (it only writes the intermediary, with actool's environment) and an `ibtoold` daemon (pid 1370 to 2016, one per actool run), which starts the render agent: `AssetCatalogSimulatorAgent` (Xcode 26, Overlays of the iPhoneSimulator platform) or `AssetCatalogAgent-AssetRuntime` (Xcode 27, `Developer/Library/Xcode/Agents`), with `--hostToRemoteFIFO/--remoteToHostFIFO` and a curated environment (DYLD_*, IB_*, SIMULATOR_*, FEATUREFLAGS_ENABLED); nothing from actool's environment.
- RB_* set on actool, in the user's launchd (`launchctl setenv` + killing the agents), in a simulator launchd (`simctl spawn booted launchctl setenv`: no device is booted, "No devices are booted") or in a wrapper: all give an empty output file (0 bytes) in all four runs.
- The wrapper route (a compiled wrapper that sets RB_* and `execv`s the real agent, placed in a shadow `DEVELOPER_DIR` tree of symlinks): the agent still starts from the real path `/Volumes/Xcode/Xcode.app/...` (ps shows it, `wrapper.log` empty), so `ibtoold` resolves the agent from its own bundle, not from `DEVELOPER_DIR`. Replacing the file in the real Xcode would mean writing to the runner's read-only Xcode volume or copying the whole app; DYLD interposition is dropped by the hardened runtime and the curated environment. Not tried further.

So the car's list stays unknown; ictool's lists (Xcode 26 `sq-base`, Xcode 27 with `--design-generation 26`) are the proxy, and the layer passes (SDF, glassHighlight, glow, shadow blur, translucency, the plus_darker noise draw) are **not ported**. For the rim, the proxy list was correct except for the corner radius (230.4 in the car), which is some evidence that the layer lists would be too, but the layer values (SDF scale, translucency ramp) have not been checked against the car.

## Per-car-picture gate (`eval_render_542.py DIR PROBE...` on the cars of runs 40926433989 (Xcode 26) and 40926439224 (Xcode 27))

before = measured tables (4.INIX-509/527), after = this branch. Xcode 27 is unchanged (tables kept), Xcode 26 changes only the light picture. Columns: exact / within one / rms / max.

Xcode 26, light: fillonly-blue 0.0440/0.9999/0.978/2 then 0.9439/0.9985/0.258/11; glass-off 0.0445/0.9982/0.980/2 then 0.9375/0.9974/0.276/11; transl-off 0.0445/0.9982/0.980/3 then 0.9375/0.9974/0.276/11; base 0.0441/0.9978/1.282/52 then 0.9371/0.9969/0.872/52; blur 0.0441/0.9978/1.281/52 then 0.9371/0.9969/0.869/52; shadow-none 0.0441/0.9994/1.277/52 then 0.9435/0.9981/0.860/52; two-layers 0.0441/0.7834/17.132/111 then 0.7007/0.7853/17.092/111; two-groups 0.0441/0.7834/17.138/111 then 0.7007/0.7853/17.097/111.
Xcode 26, dark and tinted: unchanged: fillonly-blue 1.0000 exact (rms 0); glass-off 0.9952/0.9993/0.083/2 and 0.9995/1.0000/0.021/1; transl-off 0.9952/0.9993/0.083/3 and 1.0000/1.0000/0.006/3; base 0.9947/0.9989/0.813/51 and 0.9995/0.9995/0.973/61; blur the same; shadow-none 0.9995/0.9995/0.803/51 and 0.9995/0.9995/0.968/60; two-layers 0.7670/0.7884/16.516/98 and 0.8045/0.8062/12.983/78.
Xcode 27, all unchanged: light fillonly-blue 0.3218/0.9788/2.012/33; glass-off 0.3205/0.9773/2.013/33; transl-off 0.3204/0.9771/2.014/33; base 0.3201/0.9767/2.393/71; blur 0.3201/0.9767/2.390/70; shadow-none 0.3217/0.9784/2.388/70; two-layers 0.2472/0.7733/17.501/118; two-groups 0.2472/0.7733/17.494/118. Dark: fillonly-blue 1.0000 exact; glass-off 0.9939/0.9989/0.097/3; base 0.9934/0.9983/1.269/69; two-layers 0.7623/0.7949/16.618/100. Tinted: fillonly-blue 1.0000; glass-off 0.9976/1.0000/0.049/1; base 0.9973/0.9996/1.492/81; two-layers 0.7887/0.8067/13.019/85.

The large errors (rms 12 to 17, max 78 to 118) are all in the layers (the glass, the shadow, the translucency) of `two-layers` and `two-groups`; `base` (a 32 px glyph) has its max 52 to 81 there too. Everything outside a layer is within the numbers of the layerless rows.
