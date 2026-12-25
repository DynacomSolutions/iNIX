10.INIX-796 fixture, LayoutDemo's Finder layout values. `tauri.conf.json` holds bundle.macOS.dmg as Tauri reads it. `dmg-background.png` is the 660x400 background
(rings at the two icon centres, an arrow between them); selftest.py `png()` and `bg_pixel()` regenerate it. `../layout796.dmg` was built by the real writer
from a tiny LayoutDemo.app (see `make_app()` in selftest.py), run from the repository root:
`python3 -I scripts/distribute/dist.py dmg --app LayoutDemo.app --out scripts/distribute/fixtures/layout796.dmg --hfs-tools $INIX_HFS_TOOLS --tauri-conf scripts/distribute/fixtures/layout796/tauri.conf.json`
