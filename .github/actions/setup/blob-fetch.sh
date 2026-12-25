#!/bin/sh
# 10.INIX-803: blob-fetch.sh REPO DIGEST OUT    download one registry blob (REG/v2/REPO/blobs/DIGEST) to the file OUT, its sha256 checked.
# Replaces a stream with a fixed 300 s cap per attempt, which on a slow or busy node (7.6 MB/s seen on a busy CI node: 244 s for the 1.86 GB toolchain layer, more with
# the unpack and two other pulls beside it) killed every attempt and started each retry from zero:
#   - no total cap: curl detects stalls at INIX_FETCH_STALL_RATE bytes/s for INIX_FETCH_STALL seconds (curl --speed-limit/-time);
#   - resume: OUT.part is kept between attempts (and between jobs: the caller holds the node cache's lock) and continued with an HTTP Range request;
#   - the whole file's sha256 must equal DIGEST before OUT appears; a server that ignores Range retries in a separate file.
# Hosts: the CI node's pull-through replica first (INIX_CI_REGISTRY_READ; empty for none), then the primary REG, as oras-replica.sh
# does; a blob is content-addressed, so a part from one host continues from the other. Credentials REGISTRY_USER and REGISTRY_PASSWORD go to curl on stdin,
# never on its command line.
# 10.INIX-858: the replica runs on one node (replica-node); a runner the scheduler put on another node (remote-node, when replica-node is full) reads it across the WAN at about
# 5 MB/s a stream (main runs 44043410211 and 44062158511: runner pods on remote-node, the 6.9 GB runtime layer at 5 to 6.6 MB/s, the job
# cancelled at 10 min; #936 run 44072859671 on replica-node: 123 MB/s). So the hosts are first ordered by a measured read: a Range read of the blob's first
# INIX_FETCH_PROBE bytes (default 8 MiB), at most INIX_FETCH_PROBE_TIME seconds (default 4) each. The replica is read first; when it gives
# INIX_FETCH_GOOD bytes/s or more (default 50 MB/s) the primary is not probed. One line names the rates and the host chosen.
# 13.766: five setup jobs in run 48908895771 still read the largest simulator layer at 1.5 to 2.6 MB/s at cancellation.
# If both probes are slow (below INIX_FETCH_RECHECK_RATE, default 5 MB/s), use resumable windows (INIX_FETCH_RECHECK, default 90 s).
# Recheck the other host at the end of a slow window. A recovered host can serve the remaining bytes by Range.
# A fast window, a stall or a server that rejects resume ends the rechecks. Try the other host on a stalled or interrupted stream.
# INIX_FETCH_RECHECK=0 disables rechecks.
#   blob-fetch.sh --rate REPO DIGEST   only probe; print "HOST BYTES_PER_SECOND" of the faster host (the timing job of consumer-setup.yml)
# 10.INIX-872: every probe writes its result to the node's choice file INIX_REGISTRY_CHOICE (default CI_SCRATCH/registry-choice), one line
# "HOST REPLICA_RATE PRIMARY_RATE EPOCH" (-1: not probed), which the oras shim (scripts/ci/oras-replica.sh) reads for its pulls: main run 44192269386 on remote-node,
# blob-fetch read the replica at 1.4-2.6 MB/s and used the primary, but the shim pulled the toolchain inputs from that replica one after another (110 s).
# Environment: REG, INIX_CI_REGISTRY_READ, REGISTRY_USER, REGISTRY_PASSWORD, INIX_FETCH_STALL (default 60), INIX_FETCH_STALL_RATE (default 1024),
# INIX_FETCH_TRIES (consecutive attempts without progress or total digest failures, default 5), INIX_FETCH_PROBE (0: no probe, the replica first),
# INIX_FETCH_PROBE_TIME, INIX_FETCH_GOOD, INIX_CI_PR_PREFIX (see below). Not hashed by any key(). Test: selftest_blob_fetch.py.
set -eu
mode=fetch; [ "${1:-}" != --rate ] || { mode=rate; shift; }
repo=${1:?usage: blob-fetch.sh [--rate] REPO DIGEST OUT}; dg=${2:?}; out=${3:-}
[ "$mode" = rate ] || [ -n "$out" ] || { echo "usage: blob-fetch.sh [--rate] REPO DIGEST OUT" >&2; exit 2; }
case $dg in sha256:????????????????????????????????????????????????????????????????) ;; *) echo "blob-fetch: bad digest $dg" >&2; exit 2 ;; esac
stall=${INIX_FETCH_STALL:-60}; rate=${INIX_FETCH_STALL_RATE:-1024}; tries=${INIX_FETCH_TRIES:-5}
REG=${REG:-${INIX_CI_REGISTRY:-${CI_REGISTRY_CACHE:-}}}
[ -n "$REG" ] || { echo "blob-fetch: INIX_CI_REGISTRY is not set (set INIX_CI_REGISTRY / CI_REGISTRY_CACHE or use --local-root)" >&2; exit 2; }
RP=${INIX_CI_REGISTRY_READ:-}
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
hosts=$REG; [ -z "$RP" ] || [ "$RP" = "$REG" ] || hosts="$RP $REG"
q() { printf %s "$1" | sed 's/[\\"]/\\&/g'; }
cfg() { [ -z "${REGISTRY_USER:-}" ] || printf 'user = "%s:%s"\n' "$(q "$REGISTRY_USER")" "$(q "${REGISTRY_PASSWORD:-}")"; }
# 152.654: in a run with no release login (INIX_CI_PR_PREFIX set: a pull request) a bundle that nobody has pushed to ci/NAME is in PREFIX/NAME, where the pod account of
# the run pushed it (scripts/ci/oras-replica.sh). Only a definite 404 of the primary for the blob moves the read there; main's copy is always preferred.
if [ -n "${INIX_CI_PR_PREFIX:-}" ]; then
  case $repo in ci/*)
    code=$(cfg | curl -K - -sS -I --retry 3 --connect-timeout 10 --max-time 30 -o /dev/null -w '%{http_code}' "$(url "$REG")/v2/$repo/blobs/$dg" 2>/dev/null) || code=000
    [ "$code" != 404 ] || repo=$INIX_CI_PR_PREFIX/${repo#ci/} ;;
  esac
fi
size() { if [ -f "$1" ]; then wc -c < "$1" | tr -d ' '; else echo 0; fi; }
good() { [ "sha256:$(sha256sum "$1" | cut -d' ' -f1)" = "$dg" ]; }
fetch_part() {
  cfg | curl -K - -fsS -C - --connect-timeout 30 --speed-limit "$rate" --speed-time "$stall" --max-time "$2" \
    -o "$3" -w '%{errormsg}' "$(url "$1")/v2/$repo/blobs/$dg"
}
# readrate HOST [OFFSET]: speed of a bounded Range read in bytes/s. A recheck requires a partial response.
probe=${INIX_FETCH_PROBE:-8388608}; ptime=${INIX_FETCH_PROBE_TIME:-4}; goodrate=${INIX_FETCH_GOOD:-50000000}
recheck=${INIX_FETCH_RECHECK:-90}; slowrate=${INIX_FETCH_RECHECK_RATE:-5000000}; window=
readrate() {
  offset=${2:-0}; length=$probe; limit=
  # Limit repeat probes to 1 MiB, even when a host ignores the Range request.
  if [ "$#" -gt 1 ]; then length=1048576; limit=$length; fi
  r=$(cfg | curl -K - -fsS -r "$offset-$((offset + length - 1))" ${limit:+--max-filesize "$limit"} --connect-timeout 5 --max-time "$ptime" -o /dev/null -w '%{http_code} %{speed_download}' "$(url "$1")/v2/$repo/blobs/$dg" 2>/dev/null) || true
  case $r in
  206\ *) ;;
  200\ *) if [ "$#" -gt 1 ]; then echo 0; return; fi ;;
  *) echo 0; return ;;
  esac
  echo "${r#* }" | awk '{ printf "%d", $1 }'
}
mb() { awk -v n="$1" 'BEGIN { printf "%.1f", n / 1e6 }'; }
if [ "$probe" -gt 0 ] && { [ "$mode" = rate ] || [ "$hosts" != "$REG" ]; }; then
  best=; bestr=-1; note=; rr=-1; pr=-1
  for h in $hosts; do
    r=$(readrate "$h"); note="$note${note:+, }$h $(mb "$r") MB/s"; if [ "$h" = "$REG" ]; then pr=$r; else rr=$r; fi
    [ "$r" -le "$bestr" ] || { best=$h; bestr=$r; }
    [ "$r" -lt "$goodrate" ] || break
  done
  [ "$hosts" = "$REG" ] || [ "$bestr" -le 0 ] || { CH=${INIX_REGISTRY_CHOICE:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/registry-choice}; mkdir -p "$(dirname "$CH")" 2>/dev/null
    echo "$best $rr $pr $(date +%s)" > "$CH.$$" 2>/dev/null && mv -f "$CH.$$" "$CH" 2>/dev/null || rm -f "$CH.$$"; }
  if [ "$mode" = rate ]; then echo "$best $bestr"; exit 0; fi
  [ "$best" = "${hosts%% *}" ] || hosts="$best $(echo "$hosts" | tr ' ' '\n' | grep -vxF "$best" | tr '\n' ' ')"
  if [ "$recheck" -gt 0 ] && [ "$pr" -ge 0 ] && [ "$bestr" -lt "$slowrate" ]; then window=$recheck; fi
  echo "blob-fetch: $repo@$(echo "${dg#sha256:}" | cut -c1-12): read $note; fetching from ${hosts%% *}" >&2
elif [ "$mode" = rate ]; then
  echo "$REG 0"; exit 0
fi
part=$out.part; full=$part.full
trap 'rm -f "$full"' 0
trap 'exit 1' HUP INT TERM
idle=0; bad_digests=0
while :; do
  after=$(size "$part"); before=$after; rc=1
  for h in $hosts; do
    start_size=$after; candidate=$part
    if [ -n "$window" ]; then started=$(date +%s); fi
    rc=0; error=$(fetch_part "$h" "${window:-0}" "$part") || rc=$?
    if [ "$rc" = 33 ]; then
      # Keep the resumable part until the replacement passes its digest check.
      rm -f "$full"
      window=
      rc=0; fetch_part "$h" 0 "$full" >/dev/null || rc=$?
      if [ "$rc" = 0 ]; then candidate=$full; else rm -f "$full"; fi
    fi
    after=$(size "$part")
    case $rc in
      0) break ;;
      28)
        # Curl uses code 28 for both the window deadline and the low-speed timeout.
        if [ -n "$window" ] && [ "$after" -gt "$start_size" ]; then
          case $error in "Operation timed out after "*) break ;; esac
        fi
        window= ;;
      22) [ -s "$part" ] && good "$part" && { rc=0; break; } ;;   # 416 for a part that is already whole; else 404/401: next host
    esac
    echo "blob-fetch: $h could not serve $repo@$dg (curl $rc)" >&2
  done
  if [ -f "$candidate" ] && [ "$rc" = 0 ]; then
    if good "$candidate"; then
      mv "$candidate" "$out"
      rm -f "$part"
      exit 0
    fi
    echo "blob-fetch: $repo@$dg: the downloaded file does not match its digest" >&2
    rm -f "$candidate"
    after=$(size "$part")
    bad_digests=$((bad_digests + 1))
    [ "$bad_digests" -lt "$tries" ] || { echo "blob-fetch: $repo@$dg: $bad_digests digest failures" >&2; exit 1; }
  fi
  if [ "$after" -gt "$start_size" ] && [ "$h" != "${hosts%% *}" ]; then
    hosts="$h ${hosts%% *}"
  fi
  if [ "$rc" = 28 ] && [ -n "$window" ] && [ "$after" -gt "$start_size" ]; then
    elapsed=$(( $(date +%s) - started ))
    actual=$(( (after - start_size) / (elapsed > 0 ? elapsed : 1) ))
    if [ "$actual" -ge "$slowrate" ]; then
      window=
    else
      other=$RP; [ "$h" != "$RP" ] || other=$REG
      recovered=$(readrate "$other" "$after")
      if [ "$recovered" -ge "$slowrate" ] && [ "$recovered" -ge "$((2 * actual))" ]; then
        hosts="$other $h"
        echo "blob-fetch: $repo@$dg: $h read $(mb "$actual") MB/s; resuming from $other ($(mb "$recovered") MB/s) at $after bytes" >&2
      fi
    fi
  fi
  if [ "$after" -gt "$before" ]; then idle=0; else idle=$((idle + 1)); fi
  [ $idle -lt "$tries" ] || { echo "blob-fetch: $repo@$dg: $tries attempts in a row without progress (curl $rc)" >&2; exit 1; }
  echo "blob-fetch: $repo@$dg: attempt ended at $after bytes (curl $rc), resuming" >&2
  sleep 2
done
