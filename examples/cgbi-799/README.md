# examples/cgbi-799 (10.INIX-799)

Fixtures for the CgBI form of the loose iOS app icon PNGs that actool writes with `--compress-pngs`.

- `tauri-AppIcon-60x60@2x.png`, `tauri-AppIcon-76x76@2x.png`: icons of the Tauri CLI 2.11.4 iOS template (MIT or Apache-2.0). Plain 8-bit RGB PNGs.
- `xcode27-AppIcon60x60@2x.png`, `xcode27-AppIcon76x76@2x~ipad.png`: the files Xcode 27.0 (27A266a) wrote beside Assets.car for those two icons.
  Source: `examples/tauri-ios-probe`, Mac oracle run 43515590944 (`resources` of mac-oracle.json on branch inix-781).

sha256:

```
74af92c6437a607d4145b3350427e0718bc2990eecf43496fe783b9e4630a969  tauri-AppIcon-60x60@2x.png
f57261cf6b864619b1fb007d93f9fdbb43d31cddd5a452826ff2aa194f823037  tauri-AppIcon-76x76@2x.png
9d9fe6c4b0211e55a2641c0e6244412eeaedacb99dbb9ffe4835d7633c04c190  xcode27-AppIcon60x60@2x.png
61f465729d073b888afdf6417d4fa6275c0a348f8c3711819de7bdca0840e10b  xcode27-AppIcon76x76@2x~ipad.png
```

`scripts/swiftbuild/standins/selftest_cgbi_799.py` checks that `scripts/assets/cgbi.py` turns each Tauri file into the Xcode file byte for byte,
and that the actool stand-in writes them with `--compress-pngs` for iphoneos and leaves them plain otherwise.

Not compared (the writer refuses them and the stand-in leaves a plain PNG with a warning): iphonesimulator, any alpha below 255, odd heights,
chunks other than IHDR, cHRM, bKGD, tEXt, IDAT and IEND, and the single-size icon files from `scripts/assets/iconscale.py` (they have an eXIf chunk).
