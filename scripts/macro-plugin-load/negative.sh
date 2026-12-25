#!/bin/bash
# usage: negative.sh BASE_SDKS_PATH   (dir holding the UNMODIFIED darwin.artifactbundle or the make_swift_sdk.py copy)
# Two broken copies of the bundle, each built with the same flag-free command as cell (a):
#   no-markers : lib<Module>.so markers removed from every platform      -> expect "plugin for module 'SwiftDataMacros' not found"
#   no-binary  : AppleMacrosPlugin removed, markers kept                  -> expect "failed to receive result from plugin"
# Prints one line per case: NAME rc=N matched=yes|no. Scratch: $S (default .data/.../scratch/inix-098).
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-098}
H=$(cd "$(dirname "$0")" && pwd); SP=$1
for c in no-markers no-binary; do
  rm -rf "$S/neg-$c"; mkdir -p "$S/neg-$c"
  python3 -I "$H/make_macro_bundle.py" --bundle "$SP/darwin.artifactbundle" --plugin "${PLUGIN:-$D/scratch/inix-085/plugin-build/release/AppleMacrosPlugin}" --out "$S/neg-$c/darwin.artifactbundle" >/dev/null || exit 1
  B=$S/neg-$c/darwin.artifactbundle
  if [ $c = no-markers ]; then rm -f "$B"/Developer/Platforms/*/Developer/usr/lib/swift/host/plugins/lib{SwiftData,TipKit,AppIntents,Foundation}Macros.so
  else rm -f "$B/AppleMacrosPlugin"; fi
  brc=$("$H/build-cell.sh" "neg-$c" native arm64-apple-ios debug "$S/neg-$c" --target AppleMacrosFixture | sed 's/.*rc=//')
  case $c in no-markers) pat="plugin for module 'SwiftDataMacros' not found";; *) pat="failed to receive result from plugin";; esac
  grep -q "error:.*$pat" "$S/logs/neg-$c.log" && m=yes || m=no
  echo "neg-$c rc=$brc matched=$m"; grep -m1 "error:.*$pat" "$S/logs/neg-$c.log" | cut -c1-400
done
