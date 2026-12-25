#!/bin/sh
# 4.INIX-596: fetch the Darwin root's files from the public Cirrus macos-tahoe-xcode image through the lazy layer reader, without a Mac
# and without reassembling a disk image.
#   scripts/darwinuser/fetchroot.sh ROOT WORK
# root/system.txt is read from the sealed system volume, root/data.txt from the Data volume (Xcode, the Metal toolchain asset).
# They are the sysvol.py `many` lines this row used, in order. Needs INIX_PYDEPS; INIX_LAYER_CACHE keeps the downloaded layers.
# 9.INIX-643: DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app builds the root of Xcode 27.1 from its own image (the lists name Xcode_27.app).
# The shared cache itself comes from mkroot.py (extract, patch, unpac); the manual steps are in docs/research/inix-596-darwin-userland.md.
# 9.INIX-684: DXROOT_PIN=macos13-cirrus (or macos15-cirrus) DXROOT_LIST=system-oldos.txt builds the small system-only root of an older macOS (no Xcode, so no Data volume).
# 10.INIX-760: DXROOT_DATA=consumer-data.txt reads only the XCTest runtime part of Xcode from the Data volume (the consumer root of scripts/ci/dxroot-inputs.sh).
set -eu
here=$(cd "$(dirname "$0")" && pwd); ROOT=$1; WORK=$2; mkdir -p "$ROOT" "$WORK"
APP=${DXROOT_APP:-Xcode_27.app}
sub() { sed -e "s#\$ROOT#$ROOT#g" -e "s#\$WORK#$WORK#g" -e "s#/Applications/Xcode_27\.app/#/Applications/$APP/#g" "$1"; }
# 10.INIX-891: the system pass has a stall bound, not a fixed cap. Under a memory limit the kernel throttled the old fixed 3600 s run to a stop
# (one layer load took 2230 s at almost no CPU). sysvol.py now sizes its layer cache from the cgroup limit and prints a line per layer load.
# stallbound.py stops it after DXROOT_STALL s without output, or after the ceiling. The 14400 s ceiling stays below the 480 min dxinputs job
# timeout in .github/workflows/consumer-setup.yml.
sub "$here/root/${DXROOT_LIST:-system.txt}" | python3 -I "$here/stallbound.py" --stall "${DXROOT_STALL:-900}" --ceiling "${DXROOT_SYSTEM_CEILING:-14400}" -- python3 -I "$here/sysvol.py" many
if [ -z "${DXROOT_LIST:-}" ]; then sub "$here/root/${DXROOT_DATA:-data.txt}" | SYSVOL_NAME=Data timeout 21600 python3 -I "$here/sysvol.py" many; fi
# 4.INIX-616: the any-user global domain pins AppleShowScrollBars to Always, the legacy scroller style. With the automatic setting AppKit
# starts on the overlay style and then asks the pointing-device hardware; the Mac runners answer legacy, so only the first table view of
# an ibtoold process is laid out as overlay (4.INIX-519, "cold"). Under dxrun that answer never comes and every table view would be cold.
mkdir -p "$ROOT/Library/Preferences"
# A new file is written and renamed over the old one, so a root that shares this file through a hard link keeps its own copy.
python3 -I -c 'import plistlib, sys; plistlib.dump({"AppleShowScrollBars": "Always"}, open(sys.argv[1], "wb"), fmt=plistlib.FMT_BINARY)' \
    "$ROOT/Library/Preferences/.GlobalPreferences.plist.new"
mv -f "$ROOT/Library/Preferences/.GlobalPreferences.plist.new" "$ROOT/Library/Preferences/.GlobalPreferences.plist"
