#!/bin/bash
# 10.INIX-927: macOS WebKit under dxrun. Builds wkprobe (docs/research/artifacts/inix-render-plan/wkprobe.m), runs it under lshost and machbroker as the
# 14.INIX-814 gate did, and requires the Mac's lines: wk: created, loading, start, commit, finish, and `wk: js iNIX 320`. Bounded: 150 s.
#   bash scripts/darwinuser/wk927_linux.sh OUT_DIR [LSHOST]    (the consumer entry's environment: env.sh of the setup action)
# Why LSHOST_NAMES: lshost serves the names that start with com.apple.lsd. by default (10.INIX-666: an lsd that a harness runs checks them in). WebKit's UI
# process looks up com.apple.lsd.mapdb while it makes a WKWebView. A served name answers with a port that nothing receives on, so the process waits for
# ever and `wk: created` never appears. With no lsd running, the names are not served: the look-up gets "no such service" and WebKit goes on, as in the
# 14.INIX-814 gate. The hang was not a dxrun change: commit 4787fe3a6 (the 814 merge) and main hang the same way with the default names, and both
# pass with these. WK927_NAMES overrides the list; WK927_NAMES=default keeps lshost's own default (the check must then fail).
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_MACHBROKER, DXRUN and DXROOT; INIX_DARWIN_RUN defaults to run.sh. Exit 0 when every line came.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
LS=${2:-${INIX_LSHOST_MACOS:?}}
RUN=${INIX_DARWIN_RUN:-$HERE/run.sh}
SRC=$HERE/../../docs/research/artifacts/inix-render-plan/wkprobe.m
[ -f "$SRC" ] || { echo "wk927: FAIL $SRC is missing"; exit 1; }
"$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
  -framework WebKit -framework Foundation -o "$OUT/wkprobe" "$SRC" || { echo "wk927: FAIL clang wkprobe"; exit 1; }
mkdir -p "$OUT/home" "$OUT/tmp"
NAMES=${WK927_NAMES-com.apple.security.translocation}
names=(-u LSHOST_NAMES); [ "$NAMES" = default ] || names=(LSHOST_NAMES="$NAMES")
rc=0
env "${names[@]}" TMPDIR="$OUT/tmp" HOME="$OUT/home" MACHBROKER=$INIX_MACHBROKER DXRUN_LAUNCHD=$LS LSHOST_QUIET=1 \
  timeout -k 5 150 sh "$HERE/broker.sh" sh "$RUN" 140 "$LS" "$OUT/wkprobe" > "$OUT/run.txt" 2> "$OUT/run.err" || rc=$?
echo "wk927: rc $rc"
grep -h '^wk:' "$OUT/run.txt" "$OUT/run.err" | head -12
ok=1
for l in created loading start commit finish; do grep -hq "^wk: $l\$" "$OUT/run.txt" "$OUT/run.err" || { echo "wk927: FAIL no 'wk: $l' (the Mac prints it)"; ok=0; }; done
grep -hq '^wk: js iNIX 320' "$OUT/run.txt" "$OUT/run.err" || { echo "wk927: FAIL no 'wk: js iNIX 320'"; ok=0; }
[ "$rc" = 0 ] || { echo "wk927: FAIL exit code $rc (124 is the time limit)"; ok=0; }
if [ $ok = 0 ]; then echo "wk927: last look-ups of lshost:"; grep -h '^lshost: ' "$OUT/run.err" | tail -n 6 | cut -c1-200; exit 1; fi
echo "wk927: ok"
