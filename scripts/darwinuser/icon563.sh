#!/bin/sh
# 7.INIX-563f: actool --compile of one Icon Composer probe (make_icons_503.py) under dxrun on Linux, with Apple's lsd behind lshost and the broker,
# Icon Composer.app registered by lsregister, and RB_PRINT_TREE handed to the render agent through DXRUN_CHILD_ENV (the tree goes to its stderr).
#   sh scripts/darwinuser/icon563.sh PROBE OUT [SECONDS [CATALOGUE ...]]
#   CATALOGUE paths are inside DXROOT. Pass them to compile asset catalogues with the icon bundle.
#   env: DXRUN, DXROOT (a root with Xcode_27.app, Icon Composer.app inside it, and /usr/libexec/lsd), MACHBROKER, LSHOST (lshost.c built for macOS),
#        PROBES (the probe bundles inside the root, default /Users/runner/w563/p), SOFTMTL=DYLIB and MTLHOST=BIN to give the agent softmtl and a
#        mtlhost GPU bridge. IOSURF=DYLIB adds file-backed IOSurface support.
#        DXROOT_APP selects the Xcode bundle. OUT is a new path inside the root.
#        Xcode 27.1 needs its first-launch packages in Contents/Resources/Packages and bsdtar for staging.
#        ICON563_MAC_CAR requires Lavapipe draws and exact flattened pixels against this Mac capture.
# Writes $DXROOT/OUT: Assets.car, the two PNGs, p.plist, stdout.txt, stderr.txt, result.txt (and mtlhost.log with SOFTMTL).
# Runs Apple's binaries as shipped: nothing is disassembled, decompiled or patched.
set -u
here=$(cd "$(dirname "$0")" && pwd)
: "${DXROOT:?Set DXROOT to the Darwin root}"
pr=$1; d=$2; t=${3:-900}; o=$DXROOT$d
shift 2
if [ "$#" -gt 0 ]; then shift; fi
if [ -n "${ICON563_MAC_CAR:-}" ]; then
  if [ -z "${SOFTMTL:-}" ] || [ ! -r "$ICON563_MAC_CAR" ]; then
    echo "icon563: the comparison requires SOFTMTL and a readable Mac CAR" >&2
    exit 2
  fi
  export INIX_MTLHOST_TRACE=1
fi
case "$d/" in
  /|*'/../'*|*'/./'*|//*|[!/]*) echo "icon563: OUT must be a new absolute path inside DXROOT" >&2; exit 2 ;;
esac
if [ -e "$o" ] || [ -L "$o" ]; then echo "icon563: output already exists: $o" >&2; exit 2; fi
x=/Applications/${DXROOT_APP:-Xcode_27.app}/Contents
if [ "${DXROOT_APP:-}" = Xcode_27.1.app ]; then
  python3 -IB "$here/stage_icon563.py" "$DXROOT" "$DXROOT$x/Resources/Packages" || exit 2
fi
mkdir -p "$o" || exit 2
# lsd keeps its store under the per-user folder of the uid dxrun reports (the Linux user's), next to root's
mkdir -p "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/0" "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n00003x00000z8/0" \
         "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/T" "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n00003x00000z8/T" \
         "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/C" "$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n00003x00000z8/C"
child="${DXRUN_CHILD_ENV:+$DXRUN_CHILD_ENV;}RB_PRINT_TREE=1"
inserts=
if [ -n "${IOSURF:-}" ]; then
  if [ ! -r "$IOSURF" ]; then
    echo "icon563: IOSURF must name a readable dylib" >&2
    exit 2
  fi
  inserts=$(realpath -- "$IOSURF") || exit 2
fi
if [ -n "${SOFTMTL:-}" ] || [ -n "$inserts" ]; then
  g=$(mktemp -d "${TMPDIR:-/tmp}/icon563.XXXXXX") || exit 2
  host=
  trap 'if [ -n "$host" ]; then kill "$host" 2>/dev/null; wait "$host" 2>/dev/null; fi; rm -rf "$g"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
fi
if [ -n "$inserts" ]; then
  child="$child;INIX_IOSURFACE_DIR=$g/surfaces"
fi
if [ -n "${SOFTMTL:-}" ]; then
  mkdir -p "$g/tmp" || exit 2
  INIX_MTL_TMPDIR="$g/tmp" INIX_MTL_FENCE_TIMEOUT_MS=60000 timeout $((t + 120)) "$MTLHOST" "$g/gpu" > "$o/mtlhost.log" 2>&1 &
  host=$!
  i=0
  while [ ! -p "$g/gpu/resp" ] && kill -0 "$host" 2>/dev/null && [ "$i" -lt 100 ]; do
    sleep 0.2
    i=$((i + 1))
  done
  if [ ! -p "$g/gpu/resp" ]; then
    echo "icon563: mtlhost did not create its FIFOs. See $o/mtlhost.log" >&2
    exit 2
  fi
  inserts="${inserts:+$inserts:}$SOFTMTL"
  child="$child;INIX_SOFTMTL_GPU=$g/gpu"
fi
if [ -n "$inserts" ]; then
  child="$child;DYLD_INSERT_LIBRARIES=$inserts"
fi
export DXRUN_CHILD_ENV="$child"
lsr=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
s=$(date +%s)
(cd "$o" && env DXRUN_LAUNCHD="$LSHOST" LSHOST_QUIET=1 LSHOST_AFTER=5 LSHOST_DELAY=20 timeout $((t + 40)) sh "$here/broker.sh" \
  sh "$here/run.sh" "$t" "$LSHOST" /usr/libexec/lsd -- "$lsr" -f "$x/Applications/Icon Composer.app" \
  -- "$x/Developer/usr/bin/actool" --compile "$d" --platform iphoneos --minimum-deployment-target 26.0 --target-device iphone --target-device ipad \
     --app-icon AppIcon --output-format human-readable-text --notices --warnings --errors --output-partial-info-plist "$d/p.plist" \
     "$@" "${PROBES:-/Users/runner/w563/p}/$pr/AppIcon.icon" > stdout.txt 2> stderr.txt < /dev/null); rc=$?
echo "$pr rc=$rc secs=$(( $(date +%s) - s )) car=$([ -e "$o/Assets.car" ] && echo yes || echo no)" | tee "$o/result.txt"
[ "$rc" -eq 0 ] || exit "$rc"
test -s "$o/Assets.car" || exit 1
if [ -n "${ICON563_MAC_CAR:-}" ]; then
  python3 -IB "$here/../assets/rbtree563.py" compare --require-equal "$o/Assets.car" "$ICON563_MAC_CAR" > "$o/pixels.txt"
  pixels_rc=$?
  cat "$o/pixels.txt"
  if ! grep -Eq 'mtlhost: .*\(llvmpipe \(' "$o/mtlhost.log" ||
     ! grep -Eq '^mtlhost: completed [1-9][0-9]* draws$' "$o/mtlhost.log" ||
     grep -Eq '^softmtl: (gpu: )?(not executed|ignored)' "$o/stderr.txt"; then
    echo "icon563: expected completed Lavapipe draws with no skipped GPU work" >&2
    exit 1
  fi
  exit "$pixels_rc"
fi
