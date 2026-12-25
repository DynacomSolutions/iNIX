#!/bin/sh
# 10.INIX-872: setup-rate.sh   can this node load a cold setup in INIX_SETUP_LIMIT seconds (default 180)? The pre-check of consumer-setup.yml's timing job.
# 858's check read one stream of the simulator runtime's largest layer and compared it with that runtime alone. Main run 44192269386 (remote node): it read
# 107 MB/s and measured, but the cold setup took 271 s: (1) blob-fetch.sh pulls the large layers of the trimmed Xcode bundle, the trimmed simulator runtime
# and the Darwin root at the same time (7 streams, about 10 GB), and each got 12-18 MB/s, about 100 MB/s together; (2) oras pulled the toolchain inputs
# (rust, swiftpm-driver, swbuild, tauri) from the replica, which blob-fetch had measured at 1.4-2.6 MB/s and avoided (fixed by the choice file, 872).
# So this measures what the cold setup reads, from the hosts it reads it from:
#   - the artefacts and their layer sizes from the primary's manifests: blob-fetch's (inix-xcode-trim, else the full bundle; inix-simroot-trim, else
#     inix-simroot-inputs; inix-dxroot-inputs) and oras's (rust, swiftpm-driver, swbuild, each tauri version, dxqemu inputs; 10.INIX-782: ld64);
#   - the host: blob-fetch.sh --rate on the largest layer, which also writes the node's choice file that oras-replica.sh then reads, so both tools use it;
#   - the aggregate: every blob-fetch layer read at the same time from that host for at most INIX_RATE_TIME seconds (default 10), the streams' rates added;
#   - the estimate: blob-fetch bytes / aggregate + oras bytes / the host's one-stream rate (oras pulls them one by one) + INIX_SETUP_OVERHEAD seconds
#     (default 60: unpacking and the rest, from cold runs on a local replica node that read fast: 75 s in all on #940 at 628 MB/s).
# Prints the lines it measured, then the last line "fast ESTIMATE ...", "slow ESTIMATE ..." or "fail REASON". Exit 0 for fast and slow, 1 for fail.
# Environment: REG (default INIX_CI_REGISTRY), INIX_CI_REGISTRY_READ, REGISTRY_USER, REGISTRY_PASSWORD; INIX_RATE_ARTEFACTS overrides
# the artefact list (lines "TOOL NAME TAG [FALLBACK_NAME FALLBACK_TAG]", TOOL blob or oras; the self-test; a missing 0.0.0-KEY tag is read as KEY).
# INIX_RATE_BYTES_FILE (10.INIX-935): when set, the file gets the layer bytes of the blob-fetch and oras artefacts (one number), before any host is read.
# Test: selftest_setup_rate.py.
set -eu
HERE=$(dirname "$(realpath "$0")"); REPO=$(cd "$HERE/../../.." && pwd)
REG=${REG:-${INIX_CI_REGISTRY:-${CI_REGISTRY_CACHE:-}}}; export REG
[ -n "$REG" ] || { echo "fail INIX_CI_REGISTRY is not set (set INIX_CI_REGISTRY / CI_REGISTRY_CACHE or use --local-root)"; exit 1; }
limit=${INIX_SETUP_LIMIT:-180}; over=${INIX_SETUP_OVERHEAD:-60}; T=${INIX_RATE_TIME:-10}
# mo-v3vqcw: plain HTTP only to a registry whose name or address cannot leave this host or its private network (loopback, RFC 1918, a cluster service
# name), or with INIX_CI_REGISTRY_PLAIN_HTTP=1. Every other registry is read and written over TLS, whatever flag the caller gives.
registry_plain_http() {  # HOST[:PORT]; the same text is in common-transport.sh, oras-replica.sh, blob-fetch.sh and setup-rate.sh (selftest_registry_transport.py)
  [ "${INIX_CI_REGISTRY_PLAIN_HTTP:-}" != 1 ] || return 0
  rph=${1%%/*}; rph=${rph%:*}
  case $rph in
  localhost | *.svc | *.svc.cluster.local) return 0 ;;
  *[!0-9.]* | *.*.*.*.*) return 1 ;;
  127.*.*.* | 10.*.*.* | 192.168.*.* | 172.1[6-9].*.* | 172.2[0-9].*.* | 172.3[01].*.*) return 0 ;;
  esac
  return 1
}
url() { if registry_plain_http "$1"; then echo "http://$1"; else echo "https://$1"; fi; }
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
q() { printf %s "$1" | sed 's/[\\"]/\\&/g'; }
cfg() { [ -z "${REGISTRY_USER:-}" ] || printf 'user = "%s:%s"\n' "$(q "$REGISTRY_USER")" "$(q "${REGISTRY_PASSWORD:-}")"; }
if [ -n "${INIX_RATE_ARTEFACTS:-}" ]; then printf '%s\n' "$INIX_RATE_ARTEFACTS" > "$W/list"; else
  KEY=$(sh "$REPO/scripts/ci/xcode-inputs.sh" key)
  { echo "blob inix-xcode-trim 0.0.0-$(KEY=$KEY sh "$HERE/toolchain-cache.sh" tag) inix-xcode-inputs $KEY"
    echo "blob inix-simroot-trim 0.0.0-$(sh "$HERE/simroot-cache.sh" tag) inix-simroot-inputs 0.0.0-$(sh "$REPO/scripts/ci/simroot-inputs.sh" key)"
    echo "blob inix-dxroot-inputs 0.0.0-$(sh "$REPO/scripts/ci/dxroot-inputs.sh" key)"
    for n in rust swiftpm-driver swbuild dxqemu ld64; do echo "oras inix-$n-inputs 0.0.0-$(sh "$REPO/scripts/ci/$n-inputs.sh" key)"; done
    # 10.INIX-935: the two toolchain items of the xcodeproj component (setup.sh xtfill pulls them with the toolchains-inputs recipe): they were 400 MB of the cold run that no line counted
    for i in swift-build-relocatable viraptor-actool; do echo "oras inix-toolchain-$i $(python3 -I "$REPO/scripts/ci/toolchain_tree.py" get "$REPO/scripts/ci/toolchains.lock" "$i")"; done
    for v in $(sh "$REPO/scripts/ci/tauri-inputs.sh" versions); do echo "oras inix-tauri-inputs 0.0.0-$(INIX_TAURI_CLI=$v sh "$REPO/scripts/ci/tauri-inputs.sh" key)"; done
  } > "$W/list"
fi
# manifest NAME TAG: "DIGEST SIZE" per layer, from the primary (a tag missing: nothing)
# 10.INIX-876: a tag 0.0.0-KEY that is missing is read as KEY, the order of dxroot-inputs.sh, simroot-inputs.sh and root-unpack.sh. A PR that
# changes an input's key builds and pushes it as KEY only; 0.0.0-KEY comes when main's run protects it (#955: dxqemu-inputs, "fail no ci/...").
layers() { m=$(manifest "$1" "$2"); case $m:$2 in :0.0.0-*) m=$(manifest "$1" "${2#0.0.0-}") ;; esac; printf '%s' "$m"; }
# 152.654: in a run with no release login (INIX_CI_PR_PREFIX set) a tag that ci/NAME lacks is read from PREFIX/NAME, where the run's own CI pushed it; the repository
# that served the tag goes to $W/repo (the layers below are read from it)
manifest() { for r in "ci/$1" ${INIX_CI_PR_PREFIX:+"$INIX_CI_PR_PREFIX/$1"}; do
    m=$(cfg | curl -K - -fsS --max-time 60 -H 'Accept: application/vnd.oci.image.manifest.v1+json' "$(url "$REG")/v2/$r/manifests/$2" 2>/dev/null \
      | python3 -I -c 'import json, sys; [print(x["digest"], x["size"]) for x in json.load(sys.stdin)["layers"]]' 2>/dev/null || true)
    [ -z "$m" ] || { echo "$r" > "$W/repo"; printf '%s\n' "$m"; return 0; }
  done; }
: > "$W/blob"; : > "$W/oras"
while read -r tool name tag fname ftag; do
  [ -n "$tool" ] || continue
  rm -f "$W/repo"
  m=$(layers "$name" "$tag"); [ -n "$m" ] || [ -z "${fname:-}" ] || { name=$fname; m=$(layers "$name" "$ftag"); }
  [ -n "$m" ] || { echo "fail no ci/$name:$tag in $REG"; exit 1; }
  echo "$m" | sed "s#^#$(cat "$W/repo" 2>/dev/null || echo "ci/$name") #" >> "$W/$tool"
done < "$W/list"
# 10.INIX-935: one line per artefact, so a log shows which bundles the byte budget counts and their sizes
for t in blob oras; do awk -v t="$t" '{ s[$1] += $3 } END { for (r in s) printf "artefact %s %s %d MB\n", t, r, s[r] / 1e6 }' "$W/$t" | sort; done
bb=$(awk '{ s += $3 } END { printf "%d", s }' "$W/blob"); ob=$(awk '{ s += $3 } END { printf "%d", s }' "$W/oras")
[ "$bb" -gt 0 ] || { echo "fail no blob-fetch layers"; exit 1; }
# 10.INIX-935: the timing job compares the bytes its cold run receives with these (node-load.sh verdict)
[ -z "${INIX_RATE_BYTES_FILE:-}" ] || echo "$((bb + ob))" > "$INIX_RATE_BYTES_FILE"
set -- $(sort -k3,3n "$W/blob" | tail -n 1)
set -- $(INIX_FETCH_PROBE=${INIX_FETCH_PROBE:-33554432} INIX_FETCH_PROBE_TIME=${INIX_FETCH_PROBE_TIME:-8} sh "$HERE/blob-fetch.sh" --rate "$1" "$2")
host=$1; one=$2
[ "$one" -gt 0 ] || { echo "fail no registry host serves the largest layer"; exit 1; }
# every blob-fetch layer at the same time (the large ones: blob-fetch fetches them in parallel), at most T seconds
i=0
while read -r repo dg size; do
  [ "$size" -ge 1048576 ] || continue
  i=$((i + 1)); (cfg | curl -K - -sS --max-time "$T" -o /dev/null -w '%{speed_download}\n' "$(url "$host")/v2/$repo/blobs/$dg" > "$W/agg.$i" 2>/dev/null || true) &
done < "$W/blob"
wait
agg=$(cat "$W"/agg.* 2>/dev/null | awk '{ s += $1 } END { printf "%d", s }')   # the streams ran at the same time: their rates add up
[ "$agg" -ge "$one" ] || agg=$one   # a node faster than T seconds of reads can show: one stream is a floor
est=$(awk -v bb="$bb" -v a="$agg" -v ob="$ob" -v o="$one" -v ov="$over" 'BEGIN { printf "%d", bb / a + ob / o + ov }')
mb() { awk -v n="$1" 'BEGIN { printf "%d", n / 1e6 }'; }
line="host $host for blob-fetch and oras; one stream $(mb "$one") MB/s; $i blob-fetch layers in parallel $(mb "$agg") MB/s for $(mb "$bb") MB; oras $(mb "$ob") MB; estimate $est s with ${over} s for unpacking (limit $limit s)"
if [ "$est" -le "$limit" ]; then echo "fast $est $line"; else echo "slow $est $line"; fi
