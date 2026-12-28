#!/usr/bin/env bash
# mo-eqgduz: Per-node flock-protected cache helper for liblzfse.so and extracted Metal.xctoolchain.
#
# Prevents CI jobs on warm nodes from re-downloading 7-Zip/lzfse, recompiling liblzfse.so,
# or re-streaming the Metal toolchain DMG.
#
# Usage:
#   metal-xctoolchain-cache.sh dir <pin-key>
#       Print the cache directory path for <pin-key> without creating it.
#   metal-xctoolchain-cache.sh status <pin-key>
#       Print "hit <dir>" (exit 0) if both liblzfse.so and Metal.xctoolchain are cached and ready,
#       else "miss <dir>" (exit 1).
#   metal-xctoolchain-cache.sh ensure <pin-key> -- <populate-cmd> [args...]
#       Acquire a per-node flock on <cache-root>/.lock. If <pin-key> is not ready, run
#       <populate-cmd> with METAL_CACHE_DIR=<staging-dir>, verify liblzfse.so and
#       Metal.xctoolchain exist inside <staging-dir>, atomically swap into place, mark .ready,
#       and prune stale keys (keeping the 2 newest other keys and dropping keys unused >3 days).
#       Prints the ready cache directory path on stdout.
#   metal-xctoolchain-cache.sh --self-test
#       Run deterministic mock cache-miss, cache-hit, and validation checks.
#
# Environment:
#   INIX_NODE_CACHE   Shared node cache root (default: /var/cache/ci-pkg).
#                     Entries live under $INIX_NODE_CACHE/inix-metal-xctoolchain/<pin-key>.
#   INIX_HOME         Fallback cache root parent when INIX_NODE_CACHE is not writable.
#   INIX_CACHE_WAIT   flock wait timeout in seconds (default: 900).
set -euo pipefail

cache_root() {
  local base="${INIX_NODE_CACHE:-/var/cache/ci-pkg}"
  local c="${base}/inix-metal-xctoolchain"
  if mkdir -p "$c" 2>/dev/null && [ -w "$c" ]; then
    printf '%s\n' "$c"
    return 0
  fi
  if [ -n "${INIX_HOME:-}" ]; then
    c="${INIX_HOME}/cache/inix-metal-xctoolchain"
    mkdir -p "$c"
    printf '%s\n' "$c"
    return 0
  fi
  echo "metal-xctoolchain-cache: cache root '$c' is not writable and INIX_HOME is not set" >&2
  return 1
}

cache_dir_path() {
  local key="$1"
  local base="${INIX_NODE_CACHE:-/var/cache/ci-pkg}"
  printf '%s/inix-metal-xctoolchain/%s\n' "$base" "$key"
}

validate_key() {
  local key="$1"
  if [[ ! "$key" =~ ^[A-Za-z0-9_.-]+$ ]]; then
    echo "metal-xctoolchain-cache: invalid pin-key '$key'" >&2
    return 2
  fi
}

is_ready() {
  local d="$1"
  [ -f "$d/.ready" ] && [ -f "$d/liblzfse.so" ] && [ -d "$d/Metal.xctoolchain" ]
}

prune_old() {
  local root="$1"
  local keep="$2"
  local o
  for o in $(
    {
      ls -dt "$root"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^${keep}\$" | tail -n +3 || true
      find "$root" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 2>/dev/null | sed 's#/\.ready$##' | grep -v "^${keep}\$" || true
    } | sort -u
  ); do
    chmod -R u+w "$o" 2>/dev/null || true
    rm -rf "$o"
  done
}

cmd_ensure() {
  local key="$1"
  shift
  validate_key "$key"
  if [ "${1:-}" = "--" ]; then
    shift
  fi
  if [ "$#" -eq 0 ]; then
    echo "metal-xctoolchain-cache: ensure requires a populate command after --" >&2
    return 2
  fi

  local root dest wait_s
  root="$(cache_root)"
  dest="${root}/${key}"
  wait_s="${INIX_CACHE_WAIT:-900}"

  if ! is_ready "$dest"; then
    (
      exec 9>"${root}/.lock"
      flock -w "$wait_s" 9 || {
        echo "metal-xctoolchain-cache: timed out waiting for lock ${root}/.lock" >&2
        exit 1
      }
      if ! is_ready "$dest"; then
        rm -rf "${dest}.tmp"
        mkdir -p "${dest}.tmp"
        if ! METAL_CACHE_DIR="${dest}.tmp" "$@" >&2; then
          rm -rf "${dest}.tmp"
          echo "metal-xctoolchain-cache: populate command failed for key '${key}'" >&2
          exit 1
        fi
        if [ ! -f "${dest}.tmp/liblzfse.so" ]; then
          rm -rf "${dest}.tmp"
          echo "metal-xctoolchain-cache: populate command did not create liblzfse.so in \$METAL_CACHE_DIR" >&2
          exit 1
        fi
        if [ ! -d "${dest}.tmp/Metal.xctoolchain" ]; then
          rm -rf "${dest}.tmp"
          echo "metal-xctoolchain-cache: populate command did not create Metal.xctoolchain/ in \$METAL_CACHE_DIR" >&2
          exit 1
        fi
        : > "${dest}.tmp/.ready"
        rm -rf "$dest"
        mv "${dest}.tmp" "$dest"
        prune_old "$root" "$dest"
      fi
    )
  fi

  touch "$dest/.ready"
  printf '%s\n' "$dest"
}

self_test() {
  local tmp count_file d1 d2 st out_status
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN

  count_file="${tmp}/calls"
  : > "$count_file"

  # 1. Miss on empty cache
  set +e
  out_status="$(INIX_NODE_CACHE="$tmp/cache" "$0" status "test-pin-1")"
  st=$?
  set -e
  if [ "$st" -ne 1 ] || [[ "$out_status" != miss\ * ]]; then
    echo "FAIL: expected status miss (rc=1), got rc=$st out='$out_status'" >&2
    return 1
  fi

  # 2. Cold ensure populates cache once
  d1="$(INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-1" -- bash -c '
    echo call >> "'"$count_file"'"
    mkdir -p "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin"
    printf "fake-lzfse\n" > "$METAL_CACHE_DIR/liblzfse.so"
    printf "fake-metal\n" > "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin/metal"
  ')"
  if [ ! -f "$d1/.ready" ] || [ ! -f "$d1/liblzfse.so" ] || [ ! -d "$d1/Metal.xctoolchain" ]; then
    echo "FAIL: cold ensure missing expected files in '$d1'" >&2
    return 1
  fi
  if [ "$(wc -l < "$count_file" | tr -d ' ')" != "1" ]; then
    echo "FAIL: expected 1 populate call, got $(wc -l < "$count_file")" >&2
    return 1
  fi

  # 3. Warm status reports hit
  out_status="$(INIX_NODE_CACHE="$tmp/cache" "$0" status "test-pin-1")"
  if [[ "$out_status" != "hit ${d1}" ]]; then
    echo "FAIL: expected 'hit ${d1}', got '${out_status}'" >&2
    return 1
  fi

  # 4. Warm ensure hits cache without re-running populate command
  d2="$(INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-1" -- bash -c '
    echo call >> "'"$count_file"'"
    exit 99
  ')"
  if [ "$d1" != "$d2" ]; then
    echo "FAIL: warm ensure returned different dir '$d2' vs '$d1'" >&2
    return 1
  fi
  if [ "$(wc -l < "$count_file" | tr -d ' ')" != "1" ]; then
    echo "FAIL: warm ensure re-ran populate command" >&2
    return 1
  fi

  # 5. Incomplete populate fails cleanly and leaves no .ready marker
  if INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-bad" -- bash -c 'printf "only-so\n" > "$METAL_CACHE_DIR/liblzfse.so"' >/dev/null 2>&1; then
    echo "FAIL: incomplete populate should have failed" >&2
    return 1
  fi
  if [ -e "$tmp/cache/inix-metal-xctoolchain/test-pin-bad/.ready" ]; then
    echo "FAIL: incomplete populate left .ready marker" >&2
    return 1
  fi

  # 6. Invalid key is rejected
  if INIX_NODE_CACHE="$tmp/cache" "$0" ensure "../bad" -- true >/dev/null 2>&1; then
    echo "FAIL: invalid key should have been rejected" >&2
    return 1
  fi

  echo "metal-xctoolchain-cache self-test ok"
}

case "${1:-}" in
  --self-test)
    self_test
    ;;
  dir)
    [ "$#" -eq 2 ] || { echo "usage: $0 dir <pin-key>" >&2; exit 2; }
    validate_key "$2"
    cache_dir_path "$2"
    ;;
  status)
    [ "$#" -eq 2 ] || { echo "usage: $0 status <pin-key>" >&2; exit 2; }
    validate_key "$2"
    d="$(cache_dir_path "$2")"
    if is_ready "$d"; then
      printf 'hit %s\n' "$d"
      exit 0
    fi
    printf 'miss %s\n' "$d"
    exit 1
    ;;
  ensure)
    [ "$#" -ge 3 ] || { echo "usage: $0 ensure <pin-key> -- <populate-cmd> [args...]" >&2; exit 2; }
    shift
    cmd_ensure "$@"
    ;;
  *)
    sed -n '2,25p' "$0" >&2
    exit 2
    ;;
esac
