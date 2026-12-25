#!/bin/bash
# One command for a Mac with macOS 27 (mo-hoxru0). Two questions that Linux cannot answer: does Apple's software accept the Mac apps that iNIX builds on
# Linux, and which Apple bytes does iNIX still have to match?
#
#   bash scripts/ci/macos27_verify.sh                verify the two notarised, Linux-built disk images in the history of this repository, then capture the oracle
#   bash scripts/ci/macos27_verify.sh --app FILE     verify this .dmg, .zip or .app instead (repeat --app for more files), then capture the oracle
#
#   --out DIR                       result folder, default ~/inix-macos27-<time>. DIR.tar.gz is the file to hand back
#   --no-capture | --no-verify      only the first half (Gatekeeper) | only the second half (oracle)
#   --no-launch                     do not open the apps
#   --wait SECONDS                  how long to wait for an app to start when nobody is at the terminal, default 60
#   --team ID, --bundle-id ID       team that signs the test export (default: the script asks), and its app ID (default dev.inix.throwaway)
#   --allow-provisioning-updates    let Xcode create missing profiles in that team (default: the script asks)
#
# Run it in Terminal on the Mac itself, not over SSH: the apps open on the screen. It needs no sudo. It works on copies in a temporary folder, and quits only the
# apps that it opened. The first half needs macOS and `xcrun stapler`. The second half needs Xcode 27 (scripts/bundle/mac_oracle.py).
# Exit status: 0 when each check of the first half passed and the capture ran, 1 when not, 2 for a wrong command line.

set -u
export LANG=en_US.UTF-8 COPYFILE_DISABLE=1 # COPYFILE_DISABLE: tar stores no ._ files
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
# Built on Linux, signed with a Developer ID, notarised and stapled. They are in the history only (mo-l8n0oe took them out of the tree). A blob ID is the hash of the content.
IMAGES="65a2925fccce1e365291564f5a5bfa976260f76f:CatalystLab.dmg 100c090613fccf38f78e6eba945b46c5ff57e9eb:MacLab.dmg"

usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; }
die() { echo "macos27_verify: $*" >&2; exit 2; }

APPS=() ORACLE=() OUT='' VERIFY=1 CAPTURE=1 LAUNCH=1 WAIT=60
while [ $# -gt 0 ]; do
  case $1 in
    --app | --out | --wait | --team | --bundle-id) [ $# -gt 1 ] || die "$1 needs a value" ;;
  esac
  case $1 in
    --app) [ -e "$2" ] || die "no such file: $2"; APPS+=("$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"); shift ;;
    --out) OUT=$2; shift ;;
    --wait) case $2 in '' | *[!0-9]*) die "--wait needs a number of seconds" ;; esac; WAIT=$2; shift ;;
    --team | --bundle-id) ORACLE+=("$1" "$2"); shift ;;
    --allow-provisioning-updates) ORACLE+=("$1") ;;
    --no-verify) VERIFY=0 ;;
    --no-capture) CAPTURE=0 ;;
    --no-launch) LAUNCH=0 ;;
    -h | --help) usage; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
  shift
done
[ "$VERIFY$CAPTURE" != 00 ] || die "--no-verify and --no-capture leave nothing to do"
[ "$(uname -s)" = Darwin ] || die "this script asks Apple's own tools, so it runs on a Mac only"

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT=${OUT:-$HOME/inix-macos27-$STAMP}
if [ -e "$OUT" ] || [ -e "$OUT.tar.gz" ]; then die "$OUT or $OUT.tar.gz exists already"; fi
WORK=$(mktemp -d "${TMPDIR:-/tmp}/inix27.XXXXXX") || die "cannot make a temporary folder"
WORK=$(cd "$WORK" && pwd) # without the double slash that TMPDIR ends with
MOUNTED='' PID=''
unmount() { # a scanner can hold a new volume for a moment, so -force is the second try
  [ -z "$MOUNTED" ] || hdiutil detach "$MOUNTED" >/dev/null 2>&1 || { sleep 2; hdiutil detach -force "$MOUNTED" >/dev/null 2>&1; }
  MOUNTED=''
}
finish() {
  [ -z "$PID" ] || kill -TERM "$PID" 2>/dev/null
  unmount
  rm -rf -- "$WORK"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

if [ $VERIFY = 1 ] && [ ${#APPS[@]} = 0 ]; then
  mkdir "$WORK/images"
  for i in $IMAGES; do
    if git -C "$REPO" cat-file blob "${i%%:*}" >"$WORK/images/${i#*:}" 2>/dev/null; then APPS+=("$WORK/images/${i#*:}"); fi
  done
  [ ${#APPS[@]} != 0 ] || die "this checkout has no history with the notarised images (git fetch --unshallow gets it): give a notarised file with --app"
fi
mkdir -p "$OUT" || die "cannot make the folder $OUT"
OUT=$(cd "$OUT" && pwd)

# ---------- records ----------
json() { # standard input as one JSON string. The temporary folder and the home folder get short names, so that the file names nobody's account.
  LC_ALL=C tr -d '\000-\010\013\014\016-\037\177' | W=$WORK H=$HOME LC_ALL=C awk '
    function swap(s, from, to,   i, out) {
      if (from == "" || from == "/") return s
      while ((i = index(s, from)) > 0) { out = out substr(s, 1, i - 1) to; s = substr(s, i + length(from)) }
      return out s
    }
    BEGIN { printf "\"" }
    {
      s = swap(swap(swap($0, "/private" ENVIRON["W"], "$WORK"), ENVIRON["W"], "$WORK"), ENVIRON["H"], "~")
      s = swap(swap(swap(swap(s, "\\", "\\\\"), "\"", "\\\""), "\t", "\\t"), "\r", "\\r")
      printf "%s%s", (NR > 1 ? "\\n" : ""), s
    }
    END { printf "\"" }'
}

record() { # KIND NAME RESULT EXIT COMMAND, output in $WORK/out. KIND must: counts. KIND extra: is only recorded.
  [ ! -s "$WORK/steps" ] || printf ',\n' >>"$WORK/steps"
  {
    printf '      {"name": '; printf '%s' "$2" | json
    printf ', "kind": "%s", "result": "%s", "exit": %s, "command": ' "$1" "$3" "$4"; printf '%s' "$5" | json
    printf ', "output": '; json <"$WORK/out"; printf '}'
  } >>"$WORK/steps"
  case $1:$3 in
    *:pass) echo "  pass   $2" ;;
    extra:*) echo "  -      $2: exit $4 (recorded, does not count)" ;;
    *) echo "  FAIL   $2"; sed 's/^/           /' "$WORK/out"; FAILED=$((FAILED + 1)) ;;
  esac
  [ "$3" = pass ]
}

step() { # KIND NAME PATTERN COMMAND...: passes when the command ends with 0 and its output matches PATTERN
  local kind=$1 name=$2 want=$3 code result=pass; shift 3
  "$@" >"$WORK/out" 2>&1 </dev/null; code=$?
  if [ $code -ne 0 ] || { [ -n "$want" ] && ! grep -Eq -- "$want" "$WORK/out"; }; then result=fail; fi
  record "$kind" "$name" $result $code "$*"
}

# ---------- one app ----------
quarantine() { xattr -w "$@"; } # as a browser marks a download: Gatekeeper then checks the first launch
MARK="0083;$(printf '%x' "$(date +%s)");Safari;"

running() { ps -axww -o pid= -o command= | MATCH=$MATCH awk 'index($0, ENVIRON["MATCH"]) { print $1 }'; }

windows() { # PID: the sizes of its normal windows on the screen
  osascript -l JavaScript - "$1" 2>/dev/null <<'JXA'
ObjC.import('CoreGraphics')
function run(argv) {
  const all = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly, 0)))
  return all.filter(w => w.kCGWindowOwnerPID == argv[0] && w.kCGWindowLayer == 0).map(w => w.kCGWindowBounds.Width + 'x' + w.kCGWindowBounds.Height).join(' ')
}
JXA
}

launch() { # APP: open it as Finder does, see that it stays up and has a window, then quit it
  local app=$1 name before p n=0 size answer='' result=fail code=0 opener
  name=$(basename "$app" .app)
  MATCH="/$name.app/Contents/MacOS/$(plutil -extract CFBundleExecutable raw -o - "$app/Contents/Info.plist")"
  before=" $(running | tr '\n' ' ') "
  echo "         macOS asks if you want to open \"$name\": click Open."
  [ ! -t 0 ] || echo "         (No such question and no app? Press Enter here.)"
  open -n -a "$app" >"$WORK/open" 2>&1 </dev/null & # not a step: it can wait until somebody answers macOS
  opener=$!
  while [ -z "$PID" ] || [ -n "$opener" ]; do
    for p in $(running); do case $before in *" $p "*) ;; *) PID=$p ;; esac; done
    if [ -n "$opener" ] && ! kill -0 "$opener" 2>/dev/null; then
      wait "$opener"; code=$?; opener=''
      [ $code = 0 ] || break
    elif [ -z "$PID" ] || [ -n "$opener" ]; then
      if [ -t 0 ]; then ! read -r -t 1 || break; else [ $n -lt "$WAIT" ] || break; sleep 1; n=$((n + 1)); fi
    fi
  done
  if [ -n "$opener" ]; then kill "$opener" 2>/dev/null; wait "$opener" 2>/dev/null; code=1; echo "nobody answered the question of macOS" >>"$WORK/open"; fi
  mv "$WORK/open" "$WORK/out"
  if [ $code = 0 ]; then record must "open" pass 0 "open -n -a $app"; else record must "open" fail $code "open -n -a $app"; fi
  if [ -z "$PID" ]; then
    echo "no process $MATCH" >"$WORK/out"
  else
    sleep 5; size=$(windows "$PID")
    while [ -t 0 ]; do # until a clear answer: an Enter from before is none
      printf '         Do you see the window of "%s"? [y/n] ' "$name"; read -r answer || break
      case $answer in [yYnN]*) break ;; esac
    done
    if ! kill -0 "$PID" 2>/dev/null; then echo "the app ended by itself" >"$WORK/out"; PID=''
    else
      echo "the app runs; windows on the screen: ${size:-none counted}; the user sees the window: ${answer:-not asked}" >"$WORK/out"
      case $answer in [yY]*) result=pass ;; '') [ -t 0 ] || [ -z "$size" ] || result=pass ;; esac
    fi
  fi
  code=0; [ $result = pass ] || code=1
  record must "live launch" $result $code "open -n -a $app"
  [ $result = pass ] || { # why Gatekeeper said no: its own log, only the lines about this app
    log show --last 5m --style compact --predicate 'process == "syspolicyd"' 2>/dev/null | grep -F -- "$name" >"$WORK/out"; record extra "syspolicyd log" note 0 "log show"
  }
  [ -z "$PID" ] || { kill -TERM "$PID" 2>/dev/null; PID=''; }
}

verify() { # FILE
  local src=$1 name dir app='' a before=$FAILED
  name=$(basename "$src"); COUNT=$((COUNT + 1)); dir=$WORK/$COUNT; mkdir -p "$dir/app" "$dir/volume"; : >"$WORK/steps"
  printf '\n%s\n' "$name"
  case $name in
    *.dmg)
      cp "$src" "$dir/$name"; quarantine com.apple.quarantine "$MARK" "$dir/$name"
      step must "disk image: spctl" 'source=Notarized Developer ID' spctl -a -vvv -t open --context context:primary-signature "$dir/$name"
      step must "disk image: codesign" '' codesign --verify --strict --verbose=2 "$dir/$name"
      step must "disk image: stapler validate" '' xcrun stapler validate "$dir/$name"
      step must "disk image: hdiutil verify" '' hdiutil verify "$dir/$name"
      if step must "disk image: hdiutil attach" '' hdiutil attach -nobrowse -readonly -mountpoint "$dir/volume" "$dir/$name"; then
        MOUNTED=$dir/volume
        for a in "$dir/volume"/*.app; do [ ! -d "$a" ] || ditto "$a" "$dir/app/$(basename "$a")"; done
        unmount
      fi ;;
    *.zip) ditto -x -k "$src" "$dir/app" ;;
    *.app) ditto "$src" "$dir/app/$name" ;;
  esac
  for a in "$dir/app"/*.app; do [ ! -d "$a" ] || { app=$a; break; }; done
  if [ -z "$app" ]; then
    echo "$name is not a .dmg, .zip or .app with an app at its top level" >"$WORK/out"; record must "find the app" fail 1 "ls"
  else
    quarantine -r com.apple.quarantine "$MARK" "$app"
    step must "app: spctl" 'source=Notarized Developer ID' spctl -a -vvv -t exec "$app"
    step must "app: codesign" 'satisfies its Designated Requirement' codesign --verify --deep --strict --verbose=2 "$app"
    step extra "app: signature" '' codesign -d --verbose=4 "$app"
    case $name in
      *.dmg) # its ticket is on the image. For the app alone, stapler gets the ticket from Apple and puts it on a second copy.
        ditto "$app" "$dir/stapled.app"
        step extra "app: stapler staple (a copy)" '' xcrun stapler staple "$dir/stapled.app" && step extra "app: stapler validate (a copy)" '' xcrun stapler validate "$dir/stapled.app" ;;
      *) step must "app: stapler validate" '' xcrun stapler validate "$app" ;;
    esac
    [ $LAUNCH = 0 ] || launch "$app"
  fi
  [ ! -s "$WORK/apps" ] || printf ',\n' >>"$WORK/apps"
  {
    printf '    {"file": '; printf '%s' "$name" | json
    printf ', "sha256": "%s", "result": "%s", "steps": [\n' "$([ ! -f "$src" ] || shasum -a 256 "$src" | cut -c1-64)" "$([ "$FAILED" = "$before" ] && echo pass || echo fail)"
    cat "$WORK/steps"; printf '\n    ]}'
  } >>"$WORK/apps"
}

# ---------- run ----------
MACOS=$(sw_vers -productVersion) FAILED=0 COUNT=0
echo "macOS $MACOS ($(sw_vers -buildVersion)), $(uname -m), results in $OUT"
case $MACOS in 27 | 27.*) ;; *) echo "note: this Mac does not run macOS 27, so this is not the macOS 27 answer" ;; esac

if [ $VERIFY = 1 ]; then
  : >"$WORK/steps"; : >"$WORK/apps"
  printf '\nGatekeeper\n'
  step must "assessments are on" 'assessments enabled' spctl --status
  mv "$WORK/steps" "$WORK/system"
  for a in "${APPS[@]}"; do verify "$a"; done
  {
    printf '{\n  "schema": "inix-macos27-gatekeeper-1",\n  "result": "%s",\n  "time": "%s",\n' "$([ "$FAILED" = 0 ] && echo pass || echo fail)" "$STAMP"
    printf '  "commit": "%s",\n  "macos": "%s", "build": "%s", "machine": "%s",\n' "$(git -C "$REPO" rev-parse HEAD 2>/dev/null)" "$MACOS" "$(sw_vers -buildVersion)" "$(uname -m)"
    printf '  "system": [\n'; cat "$WORK/system"; printf '\n  ],\n  "apps": [\n'; cat "$WORK/apps"; printf '\n  ]\n}\n'
  } >"$OUT/gatekeeper.json"
fi

CAPTURED=0
if [ $CAPTURE = 1 ]; then
  printf '\nOracle\n'
  # /usr/bin/python3 without developer tools only opens an installer, so ask xcode-select first
  if ! xcode-select -p >/dev/null 2>&1; then echo "  FAIL   no developer tools: install Xcode 27 and run this again with --no-verify"; CAPTURED=1
  else
    python=$(xcrun --find python3 2>/dev/null) || python=python3
    "$python" -I "$REPO/scripts/bundle/mac_oracle.py" capture --out "$OUT/oracle" ${ORACLE[@]+"${ORACLE[@]}"} || CAPTURED=1
  fi
fi

tar -czf "$OUT.tar.gz" -C "$(dirname "$OUT")" "$(basename "$OUT")" || exit 1
echo
[ $VERIFY = 0 ] || { if [ "$FAILED" = 0 ]; then echo "Gatekeeper: every check passed"; else echo "Gatekeeper: $FAILED check(s) FAILED, see above"; fi; }
[ $CAPTURE = 0 ] || { if [ $CAPTURED = 0 ]; then echo "Oracle: captured"; else echo "Oracle: NOT complete, see above"; fi; }
echo "Hand back this file: $OUT.tar.gz ($(shasum -a 256 "$OUT.tar.gz" | cut -c1-64))"
echo "It names your team, your certificate (no private key) and the devices of your profile. Send it in private and do not commit it."
[ "$FAILED$CAPTURED" = 00 ]
