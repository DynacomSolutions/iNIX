# 4.INIX-527: the host side of the Icon Composer render

Date 2026-10-29. Verdict: **the pixel-exact port of the layered render is not feasible in this writer, and the reason is now known.** What was done: the render path was read down to the GPU level, the colour pipeline of solid fills was measured at 500 colours and (once the runs finish, section 3) at all 256 grey levels, SVG layers are refused with a clear error instead of being left out of the picture silently.

## 1. Gaps first

1. **Layered pictures are still not exact.** They come out of `RenderBox` (Apple's GPU renderer behind SwiftUI), not out of code in `IconRendering`: the Swift side builds an `RBDisplayList` (`FinalizedIcon.renderAtBakedSize(to: RBDisplayList, ...)`, symbols `renderedImage(at:with:)`, `RBDevice`) and `RenderBox` compiles Metal shader source at run time (the source text is inside the binary: `metal::texture2d<half> tex; half4 sample(float2 p) ... metal::sampler(metal::filter::linear)`), samples with the GPU's hardware linear filter, blurs with its own passes, and dithers with a noise texture (`RB::Device::noise_texture`, `rb:noise-texture`, `rb:gamma-lut`, `rb:distance-lut`). Hardware texture filtering (fixed-point weights chosen by the GPU), `fast_*` math in half precision and the noise texture of the device are inputs that a CPU port cannot reproduce without a reference implementation of that GPU; a port would also need all of RenderBox's blur and compositing passes, not only the 14 shader functions of `default.metallib` (those are the highlight, glow, SDF fill and clamp passes; the rest is generated).
2. **Colour pipeline is not a table of a channel alone.** Xcode 27: for 500 solid colours the interior pixel is `colour + (0, 0, +1)` in 77 percent of the cases for blue, 0 for red and green in 78 and 89 percent, and the same input value gives different outputs depending on the other channels (inconsistencies for 45, 33 and 69 of the values of R, G, B): the pipeline mixes channels (a fitted linear map has cross terms around 1e-3 and an offset of +1.0 in blue) and adds dither. The picture of a grey fill is exact in Xcode 26 and has the one-level noise in Xcode 27.
3. **Loose icons** (120 and 152 px) are rendered by the same GPU path at their size: not reproduced (4.INIX-509).

## 2. What was read (all offline, Xcode_27.app from the Cirrus image)

- `IconRendering.framework/IconRendering` (1.1 MB arm64, 3734 named symbols; the Swift function bodies are not symbolised): imports `RenderBox`, `Metal`, `CoreImage`, `CoreGraphics`, `QuartzCore`, `CoreSVG`, `TextureIO`, `ImageIO`, `CoreUI`. Types: `ICRRenderingParameters` (Highlights, ChicletShadow, SDFGeneration, ContourGradients, LightAngles, TranslucencyEffect, FillHighlights), `ICRSimulatedGlassChicletLayer`, `FinalizedIcon`, `GlobalConfiguration`. The numeric parameters are compiled in; `RenderBox.framework` (2.7 MB) holds the renderer.
- `default.metallib`: 14 functions decoded with `air_dis.py` (4.INIX-509 section 3).
- Light direction, rim width and the other parameters would be read from the Swift code (`llvm-objdump -d` works on it; the code uses pointer authentication and Swift metadata, no symbol for the parameter constructors). Not done: it would not remove gap 1, because the shapes the parameters feed go through the GPU passes.

## 3. The colour table

Runs: `scope=icon527` (`scripts/assets/probe_527.py`): `levels LO HI` compiles the 256 grey fills one by one and prints, per level, the light picture at the pixels of the band of `icon_tables_509.bin` (zlib, base64, lines of 3000 characters: the runner's log dropped the very long lines of Xcode 27, which also lost the first answer to this probe), `colours N` prints six pixels of each of N solid fills (the 125 colours of a 6 x 6 x 6 grid and random ones). Results: `scripts/assets/icon_levels_527.bin` (7.3 MB, built by `make_icon_tables_527.py`: per band pixel the 256 differences between consecutive levels, xz; 0.65 MB for Xcode 26, 6.6 MB for Xcode 27 whose dither noise reaches most of the picture) and `examples/asset-oracle*/icon527/colours.txt` (500 fills).

What the data say:

- **Greys: exact** in both versions (the table is the measurement; Xcode 26 interior = the fill, Xcode 27 interior = the fill plus the dither noise of the device).
- **Colours: not a function of the channel alone.** Taking, per channel, the table of that channel's value gives 71.8 percent of the 9000 measured pixels exactly in Xcode 26 (0.812 in the interior, 0.65 at the rim) and 57.5 percent in Xcode 27. Where it fails the other channels matter: red gains up to 3 levels when green is high and red is low, blue gains one in Xcode 27, and so on. A single linear map in linear light does not fit (best fit 80.9 percent, errors up to 5), nor do sRGB to Display P3 and back (identity again), in float16 or float32. The pipeline is the RenderBox colour path (colour matrix, `gamma-lut`, clamps, the noise texture), so the table of a colour is a function of three channels and the pixel's noise: 16.7 million fills per picture, which is not a table.
- `iconcar.render` therefore uses the 256-level table (exact for grey fills and for the channels that do not interact) and leaves the rest as the gap above. Test `ColourPipeline` (both modes) counts the equal pixels against the 500 measured fills.

## 4. SVG layers

A layer that is an SVG is written as a layout 9 rendition (equal to actool's, 4.INIX-503) but cannot be flattened: actool rasterises it with CoreSVG and then runs the glass passes. `iconcar.render` now raises `CarError` for an SVG layer (the flattened pictures would silently leave it out before), so a bundle with an SVG layer compiles to no car instead of a wrong one.
