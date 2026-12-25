#!/bin/bash
# 10.INIX-732 Mac oracle: does a Mac attach the dmg that scripts/bundle/assemble.py make_macos_dmg writes?
# The dmg is a xorriso hybrid ISO9660/HFS+ image with a 512-byte Apple partition map.
# Before the fix the Mac refused it: `hdiutil: attach failed - error -192`.
# Usage:
#   oracle732.sh [--app NAME.app] DMG                      a dmg at a path
#   oracle732.sh [--app NAME.app] --artifact RUN_ID NAME [REPO]   the one .dmg in GitHub Actions artefact NAME of run RUN_ID
#                                                          (gh run download RUN_ID -n NAME -D DIR -R REPO; REPO defaults to DynacomSolutions/iNIX)
#   --app defaults to Demo.app (the app name that scripts/repro-signed/build.py packs).
# Prints one "== name ==" header per step. Unlike oracle726.sh, it stops at the first failure.
# A failed check prints "oracle732: FAIL <what>" to stderr and exits 1. Bad arguments exit 2.
# The EXIT trap detaches the volume if it is still attached and removes the work dir. It keeps the exit status.
set -euo pipefail

APP=Demo.app
usage() {
  echo "usage: oracle732.sh [--app NAME.app] DMG" >&2
  echo "       oracle732.sh [--app NAME.app] --artifact RUN_ID NAME [REPO]" >&2
  exit 2
}
fail() { echo "oracle732: FAIL $*" >&2; exit 1; }

if [ "${1:-}" = "--app" ]; then
  [ $# -ge 2 ] || usage
  APP=$2; shift 2
fi
[ $# -ge 1 ] || usage
SRC=path
if [ "$1" = "--artifact" ]; then
  SRC=artifact
  [ $# -ge 3 ] && [ $# -le 4 ] || usage
  RUN_ID=$2; ART=$3; REPO=${4:-DynacomSolutions/iNIX}
else
  [ $# -eq 1 ] || usage
  DMG=$1
fi

W=$(mktemp -d)
MNT=$W/mnt
ATTACHED=0
cleanup() {
  local rc=$?
  trap - EXIT
  if [ "$ATTACHED" = 1 ]; then
    hdiutil detach "$MNT" || hdiutil detach -force "$MNT" || echo "oracle732: could not detach $MNT" >&2
  fi
  rm -rf "$W"
  exit "$rc"
}
trap cleanup EXIT
mkdir "$MNT"

if [ "$SRC" = artifact ]; then
  printf '\n== artefact download ==\n'
  mkdir "$W/dl"
  gh run download "$RUN_ID" -n "$ART" -D "$W/dl" -R "$REPO"
  COUNT=$(find "$W/dl" -type f -name '*.dmg' | wc -l)
  [ "$COUNT" -eq 1 ] || fail "artefact $ART of run $RUN_ID holds $COUNT .dmg files, expected exactly 1"
  DMG=$(find "$W/dl" -type f -name '*.dmg')
fi
[ -f "$DMG" ] || fail "dmg not found: $DMG"
NAME=$(basename "$DMG")

printf '\n== host facts ==\n'
sw_vers
uname -m

printf '\n== sha256 ==\n'
shasum -a 256 "$DMG"

printf '\n== hdiutil imageinfo -verbose ==\n'
hdiutil imageinfo -verbose "$DMG"

printf '\n== hdiutil verify ==\n'
hdiutil verify "$DMG"

printf '\n== hdiutil attach ==\n'
if ! hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG"; then
  fail "hdiutil attach of $NAME"
fi
ATTACHED=1

printf '\n== volume listing ==\n'
ls -la "$MNT"
find "$MNT" -maxdepth 3 | LC_ALL=C sort

printf '\n== checks ==\n'
[ -d "$MNT/$APP" ] || fail "$APP is not a directory on the volume"
echo "ok: $APP is a directory"
[ -f "$MNT/$APP/Contents/Info.plist" ] || fail "$APP/Contents/Info.plist is not a file"
echo "ok: $APP/Contents/Info.plist is a file"
[ -L "$MNT/Applications" ] || fail "Applications is not a symlink"
TARGET=$(readlink "$MNT/Applications")
[ "$TARGET" = "/Applications" ] || fail "Applications points to '$TARGET', expected /Applications"
echo "ok: Applications -> $TARGET"

printf '\n== hdiutil detach ==\n'
hdiutil detach "$MNT"
ATTACHED=0

echo "oracle732: PASS $NAME attached, $APP and Applications -> /Applications present, detached"
