#!/bin/sh
# 10.INIX-848: usage: root-unpack.sh dxroot|simroot    the setup action's pull of the consumer Darwin root (dxroot-inputs.sh) or the iOS simulator
# runtime (simroot-inputs.sh): the same artefact, node cache and layout as their `pull` (CACHE/KEY/root, CACHE/KEY/.ready), so a node they warmed
# stays warm. Prints the root's path. Not in any key() list: changing it changes no artefact key and no node goes cold.
# What it adds to their pull (consumer CI run 43692112240: the simulator runtime's 6.9 GB layer at about 8 MB/s from the replica, under heavy node I/O
# pressure, ran past the job's 10 minutes with no output, three attempts in a row, each starting again from zero):
#   - each layer is fetched to a file in the node cache by .github/actions/setup/blob-fetch.sh (10.INIX-803): no total cap, an attempt ends only on a
#     stall (INIX_FETCH_STALL, 60 s) and is resumed with a Range request; the part is kept under the node's lock, so the next job goes on from it;
#     the whole file's sha256 is checked. Then it is unpacked (zstd, tar) and deleted.
#   - progress: a line every 30 s (INIX_UNPACK_EVERY) while a layer is fetched and while it is unpacked: GB done, MB/s, minutes left
#   - a job that waits for another's unpack on the node (the lock) prints every 30 s how far that one is
#   - layers a cancelled job had unpacked and checked are kept: the next job goes on from the next layer
# 10.INIX-825: root-unpack.sh simroot-trim   the simulator runtime without non-English localisations (ci/inix-simroot-trim, packed by
#   .github/actions/setup/simroot-cache.sh): the same fetch, progress, resume and lock, its 4 layers fetched and unpacked in parallel into their own node
#   cache (INIX_SIMROOT_TRIM_CACHE, set by common-transport.sh). Exits 3 when the artefact is not in the registry (an iNIX ref whose CI
#   has not packed it), so simroot-cache.sh pulls the full runtime instead.
# 14.INIX-809: simroot and simroot-trim roots end in the layout of a real .simruntime (scripts/ci/simroot-layout.sh: RuntimeRoot/ moved to
#   Runtime.simruntime/Contents/Resources/RuntimeRoot, RuntimeRoot a relative symlink), also a root an older iNIX unpacked. The layers keep their names.
# Test: scripts/ci/selftest_root_unpack.py; the trimmed runtime: .github/actions/setup/selftest_simroot_cache.py.
set -eu
HERE=$(dirname "$(realpath "$0")"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser
. "$HERE/common.sh"
a=${1:-}
case $a in
dxroot) ROOT=${INIX_DXROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/dxroot-inputs}; C=$INIX_DXROOT_CACHE ;;
simroot) ROOT=${INIX_SIMROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/simroot-inputs}; C=$INIX_SIMROOT_CACHE ;;
simroot-trim) ROOT=${INIX_SIMROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/simroot-inputs}; C=$INIX_SIMROOT_TRIM_CACHE ;;
*) sed -n 2,13p "$0"; exit 2 ;;
esac
NAME=inix-$a-inputs
SETUP=$REPO/.github/actions/setup; export REG
gb() { awk -v n="$1" 'BEGIN { printf "%.1f", n / 1e9 }'; }
EVERY=${INIX_UNPACK_EVERY:-30}
if [ "$a" = simroot-trim ]; then
  NAME=inix-simroot-trim; K=$(sh "$SETUP/simroot-cache.sh" tag); TAGS="0.0.0-$K"; PAR=1
  # its markers: .inix-simroot of the full runtime's key, .inix-simroot-trim of this tag
  MARK=".inix-simroot key $(sh "$HERE/simroot-inputs.sh" key)
.inix-simroot-trim tag $K"
else
  K=$(sh "$HERE/$a-inputs.sh" key); TAGS="0.0.0-$K $K"; PAR=; MARK=".inix-$a key $K"
fi
{ mkdir -p "$C" 2>/dev/null && [ -w "$C" ]; } || { C=$ROOT/cache; mkdir -p "$C"; }
D=$C/$K
# 14.INIX-809: a simulator root unpacked by an older iNIX is moved to the .simruntime layout once (simroot-layout.sh)
LAY=$HERE/simroot-layout.sh
layout() { case $a in simroot*) sh "$LAY" "$1" >/dev/null ;; esac; }
if [ -f "$D/.ready" ]; then layout "$D/root"; touch "$D/.ready"; echo "$D/root"; exit 0; fi

exec 9>"$C/.lock"
w=0
until flock -w "$EVERY" 9; do
  w=$((w + EVERY))
  [ "$w" -lt 5400 ] || { echo "$a: $C/.lock held for 90 minutes" >&2; exit 1; }
  echo "$a: waiting $w s for another job's unpack on this node: $(cat "$C/.progress" 2>/dev/null || echo 'no progress line yet')" >&2
done
if [ ! -f "$D/.ready" ]; then
  t=
  for x in $TAGS; do oras manifest fetch --plain-http "$REG/ci/$NAME:$x" > "$C/.manifest.json" 2>/dev/null && { t=$x; break; }; done
  [ -n "$t" ] || { echo "$a: no ci/$NAME:$(echo $TAGS | sed 's/ / or :/') in $REG; its CI build (consumer-setup.yml) has not run for this iNIX ref" >&2; rm -f "$C/.manifest.json"; [ -z "$PAR" ] || exit 3; exit 1; }
  # a cancelled job's unpack of this key is kept, with the layers it finished (D.tmp/.done-DIGEST); any other D.tmp goes
  if [ -f "$D.tmp/.key" ] && [ "$(cat "$D.tmp/.key")" = "$K" ]; then
    echo "$a: going on with ci/$NAME:$t in $D ($(ls -a "$D.tmp" | grep -c '^\.done-' || true) layer(s) already in)" >&2
  else
    echo "$a: unpacking ci/$NAME:$t into $D" >&2
    chmod -R u+w "$D.tmp" 2>/dev/null || true; rm -rf "$D.tmp"; mkdir -p "$D.tmp/root"; echo "$K" > "$D.tmp/.key"
  fi
  LS=$(python3 -I -c 'import json, sys
for i, x in enumerate(json.load(open(sys.argv[1]))["layers"]): print(x["digest"], x["size"], x.get("annotations", {}).get("org.opencontainers.image.title", "layer%d" % i))' "$C/.manifest.json")
  nl=$(echo "$LS" | wc -l); i=0
  for b in "$C"/.blobs/*; do [ -e "$b" ] || continue; x=$(basename "$b" .part); echo "$LS" | grep -q "^sha256:$x " || rm -f "$b"; done
  # one layer: fetch (unless a job before finished it), unpack, mark done. 10.INIX-825: the trimmed runtime's layers run at once (PAR), each with its
  # own checksum file; the folders several of them write into are made first (two tar processes making one folder at once fail one of them)
  layer() {
    i=$1; l=$2; size=$3; title=$4; h=${l#sha256:}
    [ ! -f "$D.tmp/.done-$h" ] || { echo "$a: layer $i of $nl ($title) already in" >&2; return 0; }
    # the blob, into the node cache with blob-fetch.sh (10.INIX-803: no total cap, an attempt ends only on a stall, a part is resumed with a
    # Range request, by the next job on the node too, and the whole file's sha256 is checked); a line every 30 s on how far it is
    B=$C/.blobs/$h; mkdir -p "$C/.blobs"
    if [ ! -f "$B" ]; then
      t0=$(date +%s); p0=$( [ -f "$B.part" ] && wc -c < "$B.part" || echo 0)
      [ "$p0" = 0 ] || echo "$a: layer $i of $nl ($title): $(gb "$p0") of $(gb "$size") GB already fetched by a job before, going on" >&2
      sh "$SETUP/blob-fetch.sh" "ci/$NAME" "$l" "$B" & fp=$!
      while kill -0 "$fp" 2>/dev/null; do
        k=0; while [ $k -lt "$EVERY" ] && kill -0 "$fp" 2>/dev/null; do sleep 1; k=$((k + 1)); done
        kill -0 "$fp" 2>/dev/null || break
        g=$( [ -f "$B.part" ] && wc -c < "$B.part" || echo 0); dt=$(( $(date +%s) - t0 )); r=$(( (g - p0) / (dt > 0 ? dt : 1) ))
        line="$a: layer $i of $nl ($title): $(gb "$g") of $(gb "$size") GB, $(awk -v n="$r" 'BEGIN { printf "%.1f", n / 1e6 }') MB/s, $( [ "$r" -gt 0 ] && echo "about $(( (size - g) / r / 60 + 1 )) min left" || echo "no data yet")"
        echo "$line" >&2; echo "$line" > "$C/.progress"
      done
      wait "$fp" || { echo "$a: layer $i of $nl ($title) could not be fetched" >&2; return 1; }
    fi
    # unpacked from the file (layerstream.py: a line every 30 s and the sha256 once more); a job cancelled here leaves the blob for the next one
    python3 -I "$HERE/layerstream.py" "$a: unpacking layer $i of $nl ($title)" "$size" "$C/.sum-$h" 600 "$EVERY" "$C/.progress" < "$B" | zstd -dc | tar -xf - -C "$D.tmp/root" ||
      { echo "$a: layer $i of $nl ($title) does not unpack" >&2; return 1; }
    [ "$(cat "$C/.sum-$h" 2>/dev/null)" = "$h $size" ] || { rm -f "$B" "$C/.sum-$h"; echo "$a: layer $i of $nl ($title) changed on disk after its fetch; it is fetched again by the next job" >&2; return 1; }
    rm -f "$C/.sum-$h"; : > "$D.tmp/.done-$h"; rm -f "$B"
  }
  [ -z "$PAR" ] || mkdir -p "$D.tmp/root/RuntimeRoot/System/Library/PrivateFrameworks" "$D.tmp/root/RuntimeRoot/System/Library/Caches/com.apple.dyld"
  echo "$LS" | {
    pids=
    while read -r l size title; do
      i=$((i + 1))
      if [ -n "$PAR" ]; then layer "$i" "$l" "$size" "$title" & pids="$pids $!"; else layer "$i" "$l" "$size" "$title" || exit 1; fi
    done
    bad=; for p in $pids; do wait "$p" || bad=1; done
    [ -z "$bad" ] || exit 1
  }
  rm -f "$C/.sum" "$C/.manifest.json" "$C/.progress"
  echo "$MARK" | while read -r f m; do
    grep -qxF "$m" "$D.tmp/root/$f" 2>/dev/null || { echo "$a: the unpacked root is not of $m ($f); dropping it" >&2; chmod -R u+w "$D.tmp" 2>/dev/null || true; rm -rf "$D.tmp"; exit 1; }
  done
  find "$D.tmp/root" -type f -perm /222 -exec chmod a-w {} +
  layout "$D.tmp/root"
  rm -f "$D.tmp/.key" "$D.tmp"/.done-*
  : > "$D.tmp/.ready"; mv "$D.tmp" "$D"
  # keep the 2 newest other roots of this node; a root unused for 3 days goes (as the inputs scripts' pull)
  for o in $(ls -dt "$C"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$D\$" | tail -n +3; find "$C" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 | sed 's#/\.ready$##' | grep -v "^$D\$"); do
    echo "$a: pruning $o" >&2; chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
  done
fi
exec 9>&-
layout "$D/root"   # 14.INIX-809: a root another job unpacked with an older iNIX, while this one waited for the lock
touch "$D/.ready"
# 10.INIX-753: as dxroot-inputs.sh pull: a node's root unpacked by an older pull is checked too
[ "$a" != dxroot ] || sh "$DU/session.sh" check "$D/root" >&2
echo "$D/root"
