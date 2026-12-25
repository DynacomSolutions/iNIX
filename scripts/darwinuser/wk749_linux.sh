#!/bin/bash
# 10.INIX-749, 10.INIX-954: a macOS WKWebView loads a local HTML file under dxrun, as a Playwright WebKit spec does on the Mac. Builds wkpage
# (docs/research/artifacts/inix-render-plan/wkpage.m), runs it with Apple's lsd behind lshost and machbroker, and requires
# `wk: created, loading, start, commit, finish`, `wk: response mime=text/html canShow=1 url=page.html` and `wk: js iNIX page 42 320`
# (the title, a value that a script in the page wrote, the body width).
# Each run has a 240 s limit. WK749_SNAP=require lets wkpage retry transient errors while its WebKit processes stay alive.
# When WK749_SNAP=require, wk749_snap.py checks the PNG and compares pixels against a Mac oracle PNG when available:
#   WK749_ORACLE=<path>   explicit Mac oracle PNG (fails immediately if missing; set WK749_ORACLE=none to skip oracle compare)
#   WK749_ORACLE_DIR=<d>  directory searched for the latest mac-wkpage-*.png (defaults to docs/research/artifacts/inix-render-plan)
#   WK749_ORACLE_REQUIRE=1 fail when no Mac oracle PNG is found instead of recording PENDING
#   bash scripts/darwinuser/wk749_linux.sh OUT_DIR [LSHOST]    (the consumer entry's environment: env.sh of the setup action)
#   bash scripts/darwinuser/wk749_linux.sh --spec SPEC.json OUT_DIR [LSHOST]
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_MACHBROKER, DXRUN and DXROOT; INIX_DARWIN_RUN defaults to run.sh. Exit 0 when every required line came.
set -uo pipefail
SPEC=
if [ "${1:-}" = --spec ]; then
  SPEC=${2:?spec JSON}
  shift 2
fi
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
LS=${2:-${INIX_LSHOST_MACOS:?}}
RUN=${INIX_DARWIN_RUN:-$HERE/run.sh}
SRC=$HERE/../../docs/research/artifacts/inix-render-plan/wkpage.m
[ -f "$SRC" ] || { echo "wk749: FAIL $SRC is missing"; exit 1; }
ORACLE_DIR=${WK749_ORACLE_DIR:-$HERE/../../docs/research/artifacts/inix-render-plan}
ORACLE=""
if [ -z "$SPEC" ] && [ "${WK749_SNAP:-}" = require ]; then
  if [ -n "${WK749_ORACLE:-}" ]; then
    if [ "$WK749_ORACLE" != none ]; then
      [ -f "$WK749_ORACLE" ] || { echo "wk749: FAIL WK749_ORACLE not found: $WK749_ORACLE"; exit 1; }
      ORACLE=$WK749_ORACLE
    fi
  else
    while IFS= read -r -d '' candidate; do
      ORACLE=$candidate
    done < <(
      for candidate in "$ORACLE_DIR"/mac-wkpage-*.png; do
        if [ -f "$candidate" ]; then printf '%s\0' "$candidate"; fi
      done | LC_ALL=C sort -zV
    )
    if [ -z "$ORACLE" ] && [ "${WK749_ORACLE_REQUIRE:-}" = 1 ]; then
      echo "wk749: FAIL no mac-wkpage-*.png in $ORACLE_DIR (WK749_ORACLE_REQUIRE=1)"
      exit 1
    fi
  fi
fi
build_wkpage() {
  "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
    -framework WebKit -framework AppKit -framework Foundation -o "$2" "$1"
}
# 10.INIX-954: run Apple's lsd behind lshost (default LSHOST_NAMES serves com.apple.lsd.* and com.apple.security.translocation) so LaunchServices
# seeds CoreTypes.bundle and resolves .html to public.html / text/html for file:// loads (canShow=1 under WebKit's default response policy).
# DXRUN_TASKTOKENS=1 (10.INIX-713): without it dxrun answers the Sandbox extension issue call with 0 and writes no token, so loadFileURL: gets an empty
# extension and WebKit refuses the file: "Ignoring request to load this main resource because it is outside the sandbox" (CI run 46155017896).
# With it dxrun issues and consumes a self-consistent token (fs.c sbx_extension), so WebContent can read the page directory.
# Clear DXRUN_SESSION, DXRUN_BOOTSTRAP and DXRUN_NOGUI so run.sh keeps broker.sh's private machbroker and DXRUN_TMP
# instead of joining the job's shared securityd session.
run_wkpage() {
  local run_home=$1 run_tmp=$2 run_txt=$3 run_err=$4
  shift 4
  mkdir -p "$run_home" "$run_tmp"
  rc=0
  env -u LSHOST_NAMES DXRUN_SESSION= DXRUN_BOOTSTRAP= DXRUN_NOGUI= DXRUN_TASKTOKENS=1 DXRUN_SHSEMA_SCALE="${DXRUN_SHSEMA_SCALE:-4}" LSHOST_AFTER=5 LSHOST_DELAY=15 TMPDIR="$run_tmp" HOME="$run_home" MACHBROKER=$INIX_MACHBROKER DXRUN_LAUNCHD=$LS LSHOST_QUIET=1 \
    timeout -k 5 240 sh "$HERE/broker.sh" sh "$RUN" 230 "$LS" /usr/libexec/lsd -- "WK749_SNAP=${WK749_SNAP:-}" "$@" > "$run_txt" 2> "$run_err" || rc=$?
}
if [ -n "$SPEC" ]; then
  python3 -I "$HERE/wk749_spec.py" "$SPEC" "$OUT" || exit $?
  build_wkpage "${SRC%/*}/wkspec.m" "$OUT/wkspec" || { echo "wkspec: FAIL clang wkspec" >&2; exit 1; }
  run_wkpage "$OUT/home" "$OUT/tmp" "$OUT/run.txt" "$OUT/run.err" "$OUT/wkspec" "$OUT/spec-plan.json"
  cat "$OUT/run.txt"
  # lshost can exit 0 after its child fails. Use the driver's terminal record.
  verdict=$(grep '^wkspec: ' "$OUT/run.txt" | tail -n 1)
  if [ "$rc" -eq 0 ]; then
    case "$verdict" in
      'wkspec: ok') exit 0 ;;
      'wkspec: exit 1'|'wkspec: exit 3'|'wkspec: exit 4'|'wkspec: exit 64') rc=${verdict##* } ;;
      *) echo "wkspec: FAIL missing completion marker" >&2; rc=1 ;;
    esac
  fi
  tail -n 40 "$OUT/run.err" >&2
  echo "wkspec: FAIL exit $rc (logs: $OUT/run.txt, $OUT/run.err)" >&2
  exit "$rc"
fi
build_wkpage "$SRC" "$OUT/wkpage" || { echo "wk749: FAIL clang wkpage"; exit 1; }
mkdir -p "$OUT/home" "$OUT/tmp" "$OUT/site"
cat > "$OUT/site/page.html" <<'HTML'
<!doctype html><html><head><meta charset="utf-8"><title>iNIX page</title></head>
<body style="margin:0;background:#f00"><div id="o">-</div>
<script>document.getElementById('o').textContent = String(6 * 7);</script></body></html>
HTML
build_snap_args() {
  local snap_png=$1
  SNAP_ARGS=("$snap_png")
  if [ -n "$ORACLE" ]; then
    SNAP_ARGS+=("--oracle=$ORACLE" --diff "$OUT/diff.png")
    if [ -n "${WK749_TOLERANCE:-}" ]; then SNAP_ARGS+=(--tolerance "$WK749_TOLERANCE"); fi
    if [ -n "${WK749_MIN_FRACTION:-}" ]; then SNAP_ARGS+=(--min-fraction "$WK749_MIN_FRACTION"); fi
  fi
}
snap_captured() {
  local run_txt=$1 run_err=$2 snap_png=$3
  grep -hq '^wk: snap [1-9][0-9]*x[1-9][0-9]*$' "$run_txt" "$run_err" || return 1
  grep -hEq '^wk: snap centre (24[0-9]|25[0-5]) [0-9]{1,2} [0-9]{1,2}$' "$run_txt" "$run_err" || return 1
  [ -s "$snap_png" ] || return 1
}
show_wk_lines() {
  local run_txt=$1 run_err=$2 lines total
  lines=$(grep -h '^wk:' "$run_txt" "$run_err" || true)
  total=$(printf '%s\n' "$lines" | sed '/^$/d' | wc -l)
  if [ "$total" -le 24 ]; then
    [ "$total" -eq 0 ] || printf '%s\n' "$lines"
  else
    printf '%s\n' "$lines" | head -n 12
    echo "wk749: ... ($((total - 24)) wk lines omitted)"
    printf '%s\n' "$lines" | tail -n 12
  fi
}
retryable_snap_failure() {
  local code=$1 run_txt=$2 run_err=$3
  if grep -hEq '^wk: fail(prov)? ' "$run_txt" "$run_err"; then
    return 1
  fi
  if [ "$code" = 0 ] || [ "$code" = 124 ]; then
    return 0
  fi
  grep -hEq 'WKErrorDomain [12]([^0-9]|$)|^wk: (webcontent terminated|snap timeout|snap fail )' "$run_txt" "$run_err"
}
run_wkpage "$OUT/home" "$OUT/tmp" "$OUT/run.txt" "$OUT/run.err" "$OUT/wkpage" "$OUT/site/page.html" "$OUT/snap.png"
echo "wk749: rc $rc"
show_wk_lines "$OUT/run.txt" "$OUT/run.err"
max_retries=2
if [[ "${WK749_RETRIES:-}" =~ ^[0-9]+$ ]] && [ "${#WK749_RETRIES}" -le 2 ] && [ $((10#$WK749_RETRIES)) -le 5 ]; then
  max_retries=$((10#$WK749_RETRIES))
fi
attempt=1
while [ "${WK749_SNAP:-}" = require ] && [ "$attempt" -le "$max_retries" ] && ! snap_captured "$OUT/run.txt" "$OUT/run.err" "$OUT/snap.png"; do
  if ! retryable_snap_failure "$rc" "$OUT/run.txt" "$OUT/run.err"; then
    break
  fi
  echo "wk749: retrying snapshot (attempt $((attempt + 1)) of $((max_retries + 1))) after cold GPU boot"
  cp "$OUT/run.txt" "$OUT/run.attempt${attempt}.txt"
  cp "$OUT/run.err" "$OUT/run.attempt${attempt}.err"
  rm -f "$OUT/snap.png" "$OUT/diff.png"
  retry_dir="$OUT/retry-${attempt}"
  rm -rf "$retry_dir"
  run_wkpage "$retry_dir/home" "$retry_dir/tmp" "$retry_dir/run.txt" "$retry_dir/run.err" "$OUT/wkpage" "$OUT/site/page.html" "$retry_dir/snap.png"
  cp "$retry_dir/run.txt" "$OUT/run.txt"
  cp "$retry_dir/run.err" "$OUT/run.err"
  if [ -s "$retry_dir/snap.png" ]; then cp "$retry_dir/snap.png" "$OUT/snap.png"; fi
  echo "wk749: rc $rc"
  show_wk_lines "$OUT/run.txt" "$OUT/run.err"
  attempt=$((attempt + 1))
done
ok=1
for l in created loading start commit finish; do grep -hq "^wk: $l\$" "$OUT/run.txt" "$OUT/run.err" || { echo "wk749: FAIL no 'wk: $l'"; ok=0; }; done
grep -hq '^wk: response mime=text/html canShow=1 url=page.html$' "$OUT/run.txt" "$OUT/run.err" || { echo "wk749: FAIL no 'wk: response mime=text/html canShow=1 url=page.html'"; ok=0; }
grep -hq '^wk: js iNIX page 42 320' "$OUT/run.txt" "$OUT/run.err" || { echo "wk749: FAIL no 'wk: js iNIX page 42 320'"; ok=0; }
if [ "${WK749_SNAP:-}" = require ]; then
  grep -hq '^wk: snap [1-9][0-9]*x[1-9][0-9]*$' "$OUT/run.txt" "$OUT/run.err" || { echo "wk749: FAIL no 'wk: snap WxH'"; ok=0; }
  grep -hEq '^wk: snap centre (24[0-9]|25[0-5]) [0-9]{1,2} [0-9]{1,2}$' "$OUT/run.txt" "$OUT/run.err" || { echo "wk749: FAIL snapshot centre is not red"; ok=0; }
  [ -s "$OUT/snap.png" ] || { echo "wk749: FAIL no $OUT/snap.png"; ok=0; }
  if [ -s "$OUT/snap.png" ]; then
    build_snap_args "$OUT/snap.png"
    python3 -I "$HERE/wk749_snap.py" "${SNAP_ARGS[@]}" || { echo "wk749: FAIL wk749_snap.py"; ok=0; }
    if [ -z "$ORACLE" ] && [ "${WK749_ORACLE:-}" != none ]; then
      echo "wk749: oracle PENDING (no mac-wkpage-*.png in $ORACLE_DIR; set WK749_ORACLE or commit a Mac capture)"
    fi
  fi
  [ "$rc" = 0 ] || { echo "wk749: FAIL exit code $rc (124 is the time limit)"; ok=0; }
elif grep -hq '^wk: js ' "$OUT/run.txt" "$OUT/run.err"; then
  echo "wk749: snapshot (not required): $(grep -h '^wk: snap' "$OUT/run.txt" "$OUT/run.err" | tr '\n' ';')"
else
  [ "$rc" = 0 ] || { echo "wk749: FAIL exit code $rc (124 is the time limit)"; ok=0; }
fi
if [ $ok = 0 ]; then
  if [ -n "${INIX_SIM_EVIDENCE_DIR:-}" ]; then
    mkdir -p -- "$INIX_SIM_EVIDENCE_DIR/wk749" 2>/dev/null || true
    for f in "$OUT"/run.txt "$OUT"/run.attempt*.txt; do
      [ -f "$f" ] && cp -- "$f" "$INIX_SIM_EVIDENCE_DIR/wk749/" 2>/dev/null || true
    done
    for f in "$OUT"/run.err "$OUT"/run.attempt*.err; do
      [ -f "$f" ] && cp -- "$f" "$INIX_SIM_EVIDENCE_DIR/wk749/$(basename -- "$f").log" 2>/dev/null || true
    done
  fi
  echo "wk749: last look-ups of lshost:"
  grep -h '^lshost: ' "$OUT/run.err" | tail -n 6 | cut -c1-200
  echo "wk749: last 15 lines of run.err:"
  tail -n 15 "$OUT/run.err" | cut -c1-200
  exit 1
fi
echo "wk749: ok"
