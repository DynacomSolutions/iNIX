#!/bin/bash
# usage: run.sh LABEL [CELLS] ; env MAP=1 for the deterministic-flag pass, CANON=1 to also present the run directory
# to the build at one fixed path ($S/canon) through a bind mount in a private mount namespace (the real directory differs per run).
# Runs cells.sh inside a user+network namespace (`unshare -n`, no sudo) under strace (exec, openat and network syscalls)
# and a memory-limited systemd scope. Writes $S/runs/LABEL/{strace.log,preflight.json,rc.tsv,logs,products}.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-012}
H=$(cd "$(dirname "$0")" && pwd); L=$1; C=${2:-all}; OUT=$S/runs/$L
[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -gt 600 ] || { echo "less than 600 GB free"; exit 3; }
rm -rf "$OUT"; mkdir -p "$OUT"
# Outer namespace (--map-root-user) owns the network namespace and can raise loopback: Swift Build (CFSocket wakeup pair) hangs
# without `lo`. The build then runs in a nested user namespace mapped back to the invoking uid, so passwd lookups still give
# the real home directory (SwiftPM and xtool refuse /root/.swiftpm). Only `lo` exists; there is no route off the host.
CANON_DIR=$S/canon; BIND=:
if [ -n "${CANON:-}" ]; then mkdir -p "$CANON_DIR"; BIND="mount --bind '$OUT' '$CANON_DIR'"; echo "$CANON_DIR" > "$OUT/canon.txt"; fi
NS=(unshare --net --mount --map-root-user bash -c "$BIND && ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) \"\$@\"" _)
# IMG=DIR (2.INIX-211): the build runs in bubblewrap with the extracted image.py tarball as its only root file system (read-only
# image entries, tmpfs /tmp and $HOME, the downloads read-only, $S read-write) and strace from the image. Only the launchers
# (systemd-run, timeout, nice, unshare, ip, bwrap) are host programs; nothing else of the host is visible.
if [ -n "${IMG:-}" ]; then
  BW=(bwrap --unshare-user --uid "$(id -u)" --gid "$(id -g)" --die-with-parent --chdir "$S" --setenv PATH /usr/bin --proc /proc --dev /dev --tmpfs /tmp --tmpfs "$HOME"
      --ro-bind "$HOME/.swiftpm" "$HOME/.swiftpm" --ro-bind "$D/downloads" "$D/downloads" --ro-bind-try "$D/toolchains/swift-build-patched" "$D/toolchains/swift-build-patched"
      --ro-bind-try "$D/scratch/inix-085" "$D/scratch/inix-085" --ro-bind "$H/../.." "$(cd "$H/../.." && pwd)" --bind "$S" "$S")
  for e in "$IMG"/*; do if [ -L "$e" ]; then BW+=(--symlink "$(readlink "$e")" "/$(basename "$e")"); else BW+=(--ro-bind "$e" "/$(basename "$e")"); fi; done
  NS=(unshare --net --mount --map-root-user bash -c "$BIND && ip link set lo up && exec \"\$@\"" _ "${BW[@]}")
fi
CELLOUT=$OUT; [ -n "${CANON:-}" ] && CELLOUT=$CANON_DIR
"${NS[@]}" python3 -I "$H/preflight.py" > "$OUT/preflight.json" || { echo "network namespace not isolated"; cat "$OUT/preflight.json"; exit 4; }
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 timeout "${TMO:-7200}" nice -n19 \
  "${NS[@]}" strace -f -qq -s 200 -e trace=execve,openat,%network -o "$OUT/strace.log" -- env S="$S" D="$D" ${MAP:+MAP=1} bash "$H/cells.sh" "$CELLOUT" "$C"
echo "run $L done rc=$?"
# ~/.swiftpm must stay untouched: list anything modified after the run started
find "$HOME/.swiftpm" -newer "$OUT/preflight.json" 2>/dev/null > "$OUT/swiftpm-touched.txt"; echo "~/.swiftpm entries touched: $(wc -l < "$OUT/swiftpm-touched.txt")"; cat "$OUT/rc.tsv"
# Drop build trees (several GB each); products, logs, strace and rc stay. KEEP=1 keeps everything.
[ -n "${KEEP:-}" ] || ( cd "$OUT" && rm -rf b-* src sdks sdks077 dev-stubs osxcross-target cache cfg sec gocache gotmp mc-* cmc-* swift-res xdg-cache tmp rt )
