# 10.INIX-796: dmg Finder layout, evidence

`dist.py dmg --tauri-conf` writes `/.background/<png>` and a Finder `/.DS_Store` (window, icon view, background alias, one `Iloc` per icon).
Test case: a consumer app's `bundle.macOS.dmg` values (background PNG, window 660x400, app at 180,190, Applications at 480,190).
Fixture: `scripts/distribute/fixtures/layout796.dmg`. Linux proof: self-test group 11 and `dist.py verify --tauri-conf` (`layout=pass`).

## Mac oracle (scripts/distribute/oracle796.sh, macOS 26.5)

Runs: https://github.com/DynacomSolutions/iNIX/actions/runs/44834056564 (xcode27) and
https://github.com/DynacomSolutions/iNIX/actions/runs/44834063767 (xcode26). The proof lines are in `oracle-summary.txt`.

- Seen on the Mac: `hdiutil verify` VALID, `fsck_hfs` "appears to be OK", attach OK.
- Seen on the Mac: after `open /Volumes/LayoutDemo` (LaunchServices, no Apple Event), Finder shows one onscreen window with
  bounds `10,710,660,400` (CGWindowListCopyWindowInfo). The size is the 660x400 of our `bwsp` record, so Finder reads our `.DS_Store`.
- Coordinates: CG bounds have the origin at the top left of the screen. Finder read our `WindowBounds` y (60) from the bottom
  of the screen, so `bwsp` uses Cocoa coordinates (origin bottom left). `--window-position` and Tauri's `windowPosition` therefore
  set the distance from the bottom edge, not the top edge. create-dmg's AppleScript bounds are measured from the top edge.
- Not seen on a Mac: icon positions and the background picture. The runners have no Screen Recording grant
  (`screencapture`: "could not create image from display") and no Automation grant for Finder (osascript blocked, exit 142).
  The Linux verify checks these records, and the alias carries the image's own catalog IDs.

## a consumer app's own release dmg

`LayoutDemo_0.1.1_universal.dmg` (release v0.1.1, SHA-256 bd33451c1c8b2d019414d01947d3a24e66993e334634cc0295b868249aefb056,
built by Tauri on a Mac) has no `.DS_Store` and no `.background`. Tauri passes `--skip-jenkins` to its dmg script when `CI=true`,
and that skips the Finder layout. So it gives no Finder-made reference to compare with.
It holds a volume icon (`.VolumeIcon.icns`), which `dist.py dmg` does not write yet.
