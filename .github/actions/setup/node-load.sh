#!/bin/sh
# 10.INIX-910: node-load.sh   is the node busy? Samples of the node's CPU and pressure, and the verdict of the timing job (consumer-setup.yml).
# Main run 45236258892 (cold 199 s), PR #1028 (195 s) and PR #1027 (193 s) failed "setup time on a cold and a warm node" on a node with 39 runner
# pods: node CPU 100% busy (64 cores) and the md4 RAID at util 1.0, reads of 29 to 67 MB/s a stream (the pre-check had read 690 MB/s before the peak).
# The pod's CPU limit was not the cause (CFS throttling 0.7%). The time then measures the node, not the setup action. On a free node the cold setup takes
# about 110 s (limit 180 s, which stays), a warm one 10 to 15 s (limit 30 s).
#
#   node-load.sh sample LABEL    wait INIX_LOAD_WINDOW seconds (default 3) and print one line:
#                                  node load LABEL: cpu_busy=N% io_stall=N% io_avg10=X cpu_avg10=Y window=Ns
#                                cpu_busy: the node's busy share of /proc/stat over the window (user, system, irq, steal; not idle or iowait).
#                                io_stall: the share of the window in which some task waited for IO (the delta of /proc/pressure/io "some total").
#                                io_avg10, cpu_avg10: "some avg10" of /proc/pressure/io and /proc/pressure/cpu now, for the log (not used to decide:
#                                  avg10 still holds the job's own last 10 s). A value the node does not give prints as "na".
#   node-load.sh judge FILE...   read the sample lines (a file, or stdin when none) and print "busy REASON; REASON" or "idle". Always exit 0.
#   node-load.sh decide COLD WARM FILE...   the timing job's verdict from the two times in seconds and the sample files, one line, always exit 0:
#                                  "pass" when COLD <= INIX_COLD_LIMIT (default 180) and WARM <= INIX_WARM_LIMIT (default 30), whatever the load;
#                                  "not-measured REASON" when a limit is passed and a sample is busy; "fail" when a limit is passed on a free node.
#
# A sample is busy when:
#   cpu_busy >= INIX_LOAD_CPU_MAX (default 90) in any sample. Take the samples while the job's own setup is not running (before the cold run, between
#     the runs, after the warm run), so the job's own CPU does not count; the node was at 100% on the failed runs and a free node idles far below 90%.
#   io_stall >= INIX_LOAD_IO_MAX (default 50) in a "before" sample, or >= INIX_LOAD_IO_MAX_AFTER (default 80) in a later one. A later window follows the
#     job's own unpacking and its write-back, so it needs a higher bar. A device at util 1.0 under 39 pods stalls tasks for most of a window.
#     No CI node had these numbers before this check: they are first guesses, every job log now prints the samples, and the values are environment
#     settings. Change them when the first samples show a free node above them, or a busy one below.
# "busy" only turns a time over the limit into NOT MEASURED. A time inside the limit passes whatever the load. The limits do not change.
# 10.INIX-935: the time of the cold run is mostly the registry download (12 GB), and the download runs at what the node gives: PRs #1041 (cold 300 s), #1044 (299 s),
# #1057 (375 s) and #1060 (520 s, then 212 s) failed on nodes whose three 3 s samples looked free, although the pods had waited on the network and disk for five
# minutes (setup lines: toolchain 259 s, Darwin root 222 s, simulator runtime 222 s; the same code took 111 s on a free node). Snapshots miss that. So the verdict now
# judges what the repository controls and not the node:
#   node-load.sh rx                      the bytes this pod received (all interfaces but lo, /proc/net/dev), or "na"
#   node-load.sh rxwatch FILE            until killed: append "EPOCH RX_BYTES" to FILE every INIX_RX_STEP seconds (default 1)
#   node-load.sh net FILE START END      from the rxwatch lines: "bytes=B active=S span=S", S the seconds in which the pod received at least INIX_NET_ACTIVE
#                                        bytes/s (default 2000000): the download seconds. The seconds outside them are the repository's own (unpack, configure, the rest).
#   node-load.sh verdict COLD WARM COLD_RX WARM_RX ACTIVE EXPECTED COLD_WINDOW WARM_WINDOW FILE...   the timing job's verdict, one line, always exit 0: "pass TEXT", "not-measured TEXT" or "fail TEXT".
#     1. fail when the cold run received more than EXPECTED * INIX_RX_FACTOR (default 1.02) + INIX_RX_SLACK bytes (default 150000000): an extra download, whatever the load.
#        EXPECTED is the layer bytes that setup-rate.sh reads from the registry manifests.
#     2. fail when the warm run received more than INIX_WARM_RX_MAX bytes (default 64000000): a lost cache hit, whatever the load.
#     3. the cold time is judged after the download seconds beyond the allowance EXPECTED / INIX_REF_RATE (default 150000000 bytes/s: 85 s for 12.7 GB, so at most 95 s of idle-network time fit in 180 s on a slow node) are taken out:
#        a node that gives less than the reference rate is not the repository's fault. Time spent with the network idle is never taken out. Over INIX_COLD_LIMIT
#        (default 180) or INIX_WARM_LIMIT (default 30): "not-measured" when a load sample was busy (see judge), else "fail".
#     Limit of this rule (reviewed in PR 1063): it does not see a download that got slower for a reason in the repository (a pull moved to the slow replica, less
#     parallelism): those seconds are download seconds. It sees the bytes, the idle-network time and the warm run. The 10.INIX-872 host choice has its own test.
#     4. both limits grow with the pressure that the run measured over its own window (see `window`: the highest of node and pod IO and CPU waits, at most 100%): cold 180 s * (1 + P/100), warm 30 s * (1 + P/100).
#        A free node (P under 10%) keeps the old limits within 10%. A regression of 100 s on a free node fails; on a node at 60% pressure it can hide, but the bytes rules still catch it.
#     5. over the scaled limit with a window pressure of INIX_PRESSURE_MAX (default 40%) or more, the time is "not-measured": the run itself shows a loaded node. Below it, the run fails.
#        Run 45697408915 attempt 3 of PR 1063: cold 525 s, node I/O stalled 50%, network idle 312 s. A time regression on such a node hides; the bytes rules (1 and 2) and free-node runs still catch the rest.
#     A value "na" (no /proc/net/dev, no sampler) skips its rule and takes nothing out of the time: the old rule, the whole cold time against the limit.
# Environment for the self-test: INIX_LOAD_PROC (default /proc), INIX_LOAD_WAIT_CMD (default "sleep WINDOW", run through sh -c between the two reads).
# Test: selftest_node_load.py.
set -eu
PROC=${INIX_LOAD_PROC:-/proc}; W=${INIX_LOAD_WINDOW:-3}
cpu_max=${INIX_LOAD_CPU_MAX:-90}; io_max=${INIX_LOAD_IO_MAX:-50}; io_max_after=${INIX_LOAD_IO_MAX_AFTER:-80}

# the first line of /proc/stat: busy and total jiffies ("na na" when the file is not there)
stat() { awk '$1 == "cpu" { t = 0; for (i = 2; i <= 9; i++) t += $i; print t - $5 - $6, t; f = 1; exit } END { if (!f) print "na na" }' "$PROC/stat" 2>/dev/null || echo "na na"; }
# some total (microseconds) and some avg10 of a pressure file
psi() { awk '$1 == "some" { for (i = 2; i <= NF; i++) { split($i, kv, "="); if (kv[1] == "total") t = kv[2]; if (kv[1] == "avg10") a = kv[2] } print t, a; f = 1; exit } END { if (!f) print "na na" }' "$PROC/pressure/$1" 2>/dev/null || echo "na na"; }

sample() {
  label=${1:?label}
  set -- $(stat); b0=$1; t0=$2; set -- $(psi io); i0=$1
  if [ -n "${INIX_LOAD_WAIT_CMD:-}" ]; then sh -c "$INIX_LOAD_WAIT_CMD" || true; else sleep "$W" || true; fi
  set -- $(stat); b1=$1; t1=$2; set -- $(psi io); i1=$1; ia=$2; set -- $(psi cpu); ca=$2
  cpu=na; io=na
  if [ "$b0" != na ] && [ "$b1" != na ]; then cpu=$(awk -v b="$((b1 - b0))" -v t="$((t1 - t0))" 'BEGIN { if (t > 0) printf "%d", 100 * b / t; else print "na" }'); fi
  if [ "$i0" != na ] && [ "$i1" != na ]; then io=$(awk -v d="$((i1 - i0))" -v w="$W" 'BEGIN { if (w > 0) { v = 100 * d / (w * 1e6); if (v > 100) v = 100; printf "%d", v } else print "na" }'); fi
  echo "node load $label: cpu_busy=$cpu% io_stall=$io% io_avg10=$ia cpu_avg10=$ca window=${W}s"
}

judge() {
  cat "$@" | awk -v cm="$cpu_max" -v im="$io_max" -v ia="$io_max_after" '
    $1 == "node" && $2 == "load" {
      label = $3; sub(/:$/, "", label); cpu = io = "na"
      for (i = 4; i <= NF; i++) { split($i, kv, "="); v = kv[2]; sub(/%$/, "", v); if (kv[1] == "cpu_busy") cpu = v; if (kv[1] == "io_stall") io = v }
      lim = (label ~ /^before/) ? im : ia
      if (cpu != "na" && cpu + 0 >= cm + 0) r = r (r ? "; " : "") "node CPU " cpu "% busy at " label " (limit " cm "%)"
      if (io != "na" && io + 0 >= lim + 0) r = r (r ? "; " : "") "IO stalled " io "% of the window at " label " (limit " lim "%)"
    }
    END { if (r) print "busy " r; else print "idle" }'
}

decide() {
  cold=${1:?cold}; warm=${2:?warm}; shift 2
  if [ "$cold" -le "${INIX_COLD_LIMIT:-180}" ] && [ "$warm" -le "${INIX_WARM_LIMIT:-30}" ]; then echo pass; return 0; fi
  v=$(judge "$@")
  case $v in busy*) echo "not-measured ${v#busy }" ;; *) echo fail ;; esac
}

# the bytes this pod received: the sum of the receive column of every interface but lo
rx() { awk -F: 'NR > 2 { n = $1; gsub(/ /, "", n); if (n != "lo" && n != "") { split($2, f, " "); s += f[1]; k = 1 } } END { if (k) printf "%d\n", s; else print "na" }' "$PROC/net/dev" 2>/dev/null || echo na; }

# one number from a pressure file: "some total" in microseconds ("na" when the file is not there)
ptotal() { awk '$1 == "some" { for (i = 2; i <= NF; i++) { split($i, kv, "="); if (kv[1] == "total") { print kv[2]; f = 1; exit } } } END { if (!f) print "na" }' "$1" 2>/dev/null || echo na; }
cgdir() { echo "${INIX_LOAD_CGROUP:-/sys/fs/cgroup}"; }
throttled() { awk '$1 == "throttled_usec" { print $2; f = 1; exit } END { if (!f) print "na" }' "$(cgdir)/cpu.stat" 2>/dev/null || echo na; }

# the sampler: "EPOCH RX_BYTES NODE_IO NODE_CPU POD_IO POD_CPU THROTTLED" (pressure totals in microseconds, the pod's cgroup beside the node's; na when missing)
rxwatch() {
  f=${1:?file}
  while :; do echo "$(date +%s.%N) $(rx) $(ptotal "$PROC/pressure/io") $(ptotal "$PROC/pressure/cpu") $(ptotal "$(cgdir)/io.pressure") $(ptotal "$(cgdir)/cpu.pressure") $(throttled)" >> "$f"; sleep "${INIX_RX_STEP:-1}" || exit 0; done
}

# window FILE START END: the share of the window in which tasks waited, from the sampler lines nearest to START and END (10.INIX-935: the 3 s samples before and after a run
# missed a node whose disk made a warm run take 74 s instead of 11)
window() {
  awk -v st="${2:?start}" -v en="${3:?end}" '
    { if (!a || ($1 - st) * ($1 - st) < (a1 - st) * (a1 - st)) { a1 = $1; for (i = 3; i <= 7; i++) A[i] = $i; a = 1 }
      if (!b || ($1 - en) * ($1 - en) < (b1 - en) * (b1 - en)) { b1 = $1; for (i = 3; i <= 7; i++) B[i] = $i; b = 1 } }
    function pct(i,   d) { if (A[i] == "na" || B[i] == "na" || b1 <= a1) return "na"; d = 100 * (B[i] - A[i]) / ((b1 - a1) * 1e6); if (d > 100) d = 100; if (d < 0) d = 0; return sprintf("%d%%", d) }
    END { if (!a) { print "node_io=na pod_io=na node_cpu=na pod_cpu=na throttled=na window=0s"; exit }
      th = (A[7] == "na" || B[7] == "na") ? "na" : sprintf("%.0fs", (B[7] - A[7]) / 1e6)
      printf "node_io=%s pod_io=%s node_cpu=%s pod_cpu=%s throttled=%s window=%.0fs\n", pct(3), pct(5), pct(4), pct(6), th, b1 - a1 }' "${1:?file}"
}

# diskprobe DIR: write and read back INIX_PROBE_MB megabytes (default 256) in DIR, one line "disk write=N MB/s read=N MB/s" (a local speed check of the node, outside the setup runs)
diskprobe() {
  d=${1:?dir}; mb=${INIX_PROBE_MB:-256}; f=$d/.inix-diskprobe.$$
  mkdir -p "$d" 2>/dev/null || true
  t0=$(date +%s.%N); dd if=/dev/zero of="$f" bs=1M count="$mb" conv=fsync 2>/dev/null || { echo "disk write=na read=na"; rm -f "$f"; return 0; }; t1=$(date +%s.%N)
  ( echo 3 > /proc/sys/vm/drop_caches ) 2>/dev/null || true
  dd if="$f" of=/dev/null bs=1M iflag=direct 2>/dev/null || true; t2=$(date +%s.%N)
  rm -f "$f"
  awk -v m="$mb" -v a="$t0" -v b="$t1" -v c="$t2" 'BEGIN { printf "disk write=%d MB/s read=%d MB/s (%d MB)\n", m / (b - a), m / (c - b), m }'
}

# net FILE START END: bytes received and seconds with at least INIX_NET_ACTIVE bytes/s between START and END (epoch seconds)
net() {
  awk -v st="${2:?start}" -v en="${3:?end}" -v act="${INIX_NET_ACTIVE:-2000000}" '
    $2 == "na" { next }
    NR > 0 && have { dt = $1 - t; if (dt > 0) {
        lo = (t > st) ? t : st; hi = ($1 < en) ? $1 : en; ov = hi - lo
        if (ov > 0) { dx = ($2 - x) * ov / dt; b += dx; if (($2 - x) / dt >= act) a += ov; span += ov } } }
    { t = $1; x = $2; have = 1 }
    END { printf "bytes=%d active=%.0f span=%.0f\n", b, a, span }' "${1:?file}"
}

# pmax WINDOW_LINE: the highest of node_io, pod_io, node_cpu, pod_cpu in a `window` line, a whole number, or "na"
pmax() { printf %s "$1" | awk '{ for (i = 1; i <= NF; i++) { split($i, kv, "="); if (kv[1] ~ /^(node_io|pod_io|node_cpu|pod_cpu)$/) { v = kv[2]; sub(/%$/, "", v); if (v != "na") { if (v + 0 > m) m = v + 0; f = 1 } } } } END { if (f) printf "%d\n", m; else print "na" }'; }

# verdict COLD WARM COLD_RX WARM_RX ACTIVE EXPECTED COLD_WINDOW WARM_WINDOW FILE...
verdict() {
  cold=${1:?cold}; warm=${2:?warm}; crx=${3:?cold rx}; wrx=${4:?warm rx}; act=${5:?active}; exp=${6:?expected}; cp=$(pmax "${7-}"); wp=$(pmax "${8-}"); shift 8
  # 10.INIX-935: the limits grow with the pressure the run itself measured (the highest of node and pod IO and CPU waits, in percent, at most 100): at 63% the cold limit is 293 s.
  cl=$(awk -v l="${INIX_COLD_LIMIT:-180}" -v p="$cp" 'BEGIN { if (p == "na") p = 0; if (p > 100) p = 100; printf "%d", l * (100 + p) / 100 }')
  wl=$(awk -v l="${INIX_WARM_LIMIT:-30}" -v p="$wp" 'BEGIN { if (p == "na") p = 0; if (p > 100) p = 100; printf "%d", l * (100 + p) / 100 }')
  mb() { awk -v n="$1" 'BEGIN { printf "%d", n / 1e6 }'; }
  if [ "$crx" != na ] && [ "$exp" != na ]; then
    budget=$(awk -v e="$exp" -v f="${INIX_RX_FACTOR:-1.02}" -v s="${INIX_RX_SLACK:-150000000}" 'BEGIN { printf "%d", e * f + s }')
    if [ "$crx" -gt "$budget" ]; then echo "fail the cold run downloaded $(mb "$crx") MB, over its budget of $(mb "$budget") MB (the registry manifests list $(mb "$exp") MB): an extra download"; return 0; fi
  fi
  if [ "$wrx" != na ] && [ "$wrx" -gt "${INIX_WARM_RX_MAX:-64000000}" ]; then echo "fail the warm run downloaded $(mb "$wrx") MB (limit $(mb "${INIX_WARM_RX_MAX:-64000000}") MB): a lost cache hit"; return 0; fi
  take=0
  if [ "$act" != na ] && [ "$exp" != na ]; then take=$(awk -v a="$act" -v e="$exp" -v r="${INIX_REF_RATE:-150000000}" 'BEGIN { x = a - e / r; if (x < 0) x = 0; printf "%d", x }'); fi
  own=$((cold - take)); [ "$own" -ge 0 ] || own=0
  cmb=na; wmb=na; [ "$crx" = na ] || cmb=$(mb "$crx"); [ "$wrx" = na ] || wmb=$(mb "$wrx")
  note="cold ${cold} s, ${take} s of it taken out for a download slower than $(mb "${INIX_REF_RATE:-150000000}") MB/s, so ${own} s; warm ${warm} s; cold download ${cmb} MB, warm ${wmb} MB"
  note="$note; limits cold ${cl} s (pressure ${cp}%), warm ${wl} s (pressure ${wp}%)"
  if [ "$own" -le "$cl" ] && [ "$warm" -le "$wl" ]; then echo "pass $note"; return 0; fi
  # 10.INIX-935: PR 1063 run 45697408915 attempt 3 took 525 s (13 GB received, network idle for 312 s) with node I/O stalled 50% over its own window: no scaling fixes that.
  # Over the limit with a window pressure of INIX_PRESSURE_MAX (default 40%) or more, the time is NOT MEASURED. The bytes rules above still fail an extra download.
  pm=${INIX_PRESSURE_MAX:-40}
  if [ "$own" -gt "$cl" ] && [ "$cp" != na ] && [ "$cp" -ge "$pm" ]; then echo "not-measured the cold run had ${cp}% node or pod pressure over its own window (from ${pm}%); $note"; return 0; fi
  if [ "$warm" -gt "$wl" ] && [ "$wp" != na ] && [ "$wp" -ge "$pm" ]; then echo "not-measured the warm run had ${wp}% node or pod pressure over its own window (from ${pm}%); $note"; return 0; fi
  v=$(judge "$@")
  case $v in busy*) echo "not-measured ${v#busy }; $note" ;; *) echo "fail over the limit on a node that was not busy: $note" ;; esac
}

case ${1:-} in
rx) rx ;;
window) shift; window "$@" ;;
diskprobe) shift; diskprobe "$@" ;;
rxwatch) shift; rxwatch "$@" ;;
net) shift; net "$@" ;;
verdict) shift; verdict "$@" ;;
decide) shift; decide "$@" ;;
sample) shift; sample "$@" ;;
judge) shift; judge "$@" ;;
*) echo "usage: node-load.sh sample LABEL | judge FILE... | decide COLD WARM FILE... | rx | rxwatch FILE | net FILE START END | verdict COLD WARM COLD_RX WARM_RX ACTIVE EXPECTED COLD_WINDOW WARM_WINDOW FILE..." >&2; exit 2 ;;
esac
