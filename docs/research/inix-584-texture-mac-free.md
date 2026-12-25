# 4.INIX-584: texture checks without a Mac

Goal: no texture or TextureConverter result depends on a Mac runner any more. Every Mac job that touches textures is listed in `docs/research/inix-584-texture-mac-inventory.json`; `scripts/texture-native/mac_inventory.py` (runner cell `texture-mac-inventory`) fails when a texture selector of `apple-tools-oracle.yml` or `actool-oracle.yml` is missing from it, a fixture is missing or empty, or a consumer cell is not in the manifest.

## Inventory (all six scopes are fixture-only)

| Workflow, selector | Xcode 26 fixture | Xcode 27 fixture | Linux consumer |
|---|---|---|---|
| apple-tools-oracle `mode=texture` | `inix-528/oracle/tex` | `inix-528/oracle-xcode27/tex` | `texture-native-tc27`, `metal-wine-texture27` |
| `mode=texture-probe` | `inix-528/oracle/probe` | `inix-528/oracle-xcode27/probe` | `assets-texture-probe528` |
| `mode=texture-trace` | `inix-528/oracle/trace` | `inix-528/oracle-xcode27/trace` | `assets-texture-probe528` |
| `mode=texture-lab-*` | `inix-584/oracle-xcode26/lab-*` (new) | `inix-545/oracle-xcode27/lab-*` | CI job `texture-oracle` (`ci_oracle.py`), cell `texture-native-lab-expect` |
| actool-oracle `scope=texture237` | `inix-237`, `inix-237-textures.json` | `examples/asset-oracle-xcode27/t237`, `inix-497-textures27.json` | `assets-vtexture-selftest` |
| `scope=texture460` | `examples/asset-oracle/t460`, `t471` | `examples/asset-oracle-xcode27/t460`, `t471` | `assets-texturecar-selftest`, `assets-texture-probe528` |

The one capture that was missing was the Xcode 26 lab: `apple-tools-oracle.yml` gained a job `texture-lab26` (mode `texture-lab-all` runs the five case lists, 5 tarballs in one dispatch) and it ran once on Xcode 26.0 (17A324): run 41098514163, 104 + 30 + 14 + 37 + 150 cases, all `rc=0`, committed under `docs/research/artifacts/inix-584/oracle-xcode26`. It is the last capture: the scopes are marked fixture-only and need no further dispatch for these two releases.

## The Linux gate

`scripts/texture-native/ci_oracle.py` builds tc27 from the pinned sources (fetch.sh, build.sh) and compares it with the committed Apple output: the 69 fixture cases (`selftest.py`) and the five labs (`lab_compare.py`) against `lab_expect.json` (equal counts that must not fall, differ must stay 0). CI job `texture-oracle` runs it on a k3s runner and `ci-gate` requires it. The offline cell `texture-native-lab-expect` checks the expectation file against the case lists and the committed outputs in the normal Python self-test job. Proof with no Mac: the cells `assets-vtexture-selftest`, `assets-texturecar-selftest`, `assets-texture-probe528`, `metal-wine-texture27`, `texture-native-tc27`, `texture-native-lab-expect`, `texture-mac-inventory` and the four `metal-wine-texture_*-selftest` cells were run locally in a network-less user namespace (`unshare -rn`): 11 pass, 0 fail, and `ci_oracle.py` (fixtures plus all labs) ran there too with a built binary: 68 equal / 1 no-oracle of 69, labs gamma 14/0/0, mips 30/0/0, enc 104/0/0, hdr 36/1/0, curves 141/1/0 (equal/refused/different).

## Xcode 26 output from the binary

Apple's Xcode 26.0 TextureConverter (4.0.200200, `Developer/usr/bin`, 7 191 488 bytes) was extracted from the public Cirrus image `ghcr.io/cirruslabs/macos-tahoe-xcode:26` (manifest `sha256:49c83cf0...eaa95`, 4.9 GB of layers) with the lazy layer reader, no Mac. It has no `PixelBuffer` class: the gamma and RGBM paths of Xcode 26 are the stock NVTT `nvtt::Surface::toLinear/toGamma/toSrgb/toLinearFromSrgb/toRGBM` over `nv::FloatImage` with `nv::powf_11_5` and `powf_5_11`, whereas Xcode 27 moved to `PixelBuffer` with its own vector log2/exp2 code (INIX-580). That is the reason 30 of the 68 compared cases differ between releases in more than the version string. The Xcode 26 lab outputs against Xcode 27: gamma 4 of 14 files differ only in the version string, mips 0 of 30, enc 81 of 104, hdr 33 of 37, curves 19 of 142 (the rest differ in data).

## Remaining Mac dependencies in texture work

1. **A new TextureConverter or Xcode release.** Fixtures cover Xcode 26.0 and 27.0 only; a newer release is a new capture, then fixture-only again.
2. **A Linux emulation of the Xcode 26 lab.** tc27 writes Xcode 27 output. The Xcode 26 lab output is committed and the Wine build of Apple's Windows 4.0 tool stays the Linux stand-in for 26 (`texture27.py`); a native `tc27 --xcode=26` would use NVTT's own curves (which the pinned NVTT already has) but is not written, so nothing compares tc27 against the Xcode 26 lab yet.
3. **CoreUI decode of a changed car.** `payload234` needs a macOS framework; the last decode is committed (`inix-497-coreui27.json`, 182 of 182 hashes) and Linux cells compare cars with the committed actool cars.
4. **Cases tc27 refuses.** Counts in `lab_expect.json` (hdr 1, curves 1 refused): their Xcode output is committed, no tool runs.
