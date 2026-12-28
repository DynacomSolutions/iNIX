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
#       Print "hit <dir>" (exit 0) if both liblzfse.so and Metal.xctoolchain are cached,
#       marked .ready, and pass .sha256 digest verification; else "miss <dir>" (exit 1).
#   metal-xctoolchain-cache.sh ensure <pin-key> -- <populate-cmd> [args...]
#       Acquire a flock on <cache-root>/.lock. If <pin-key> is not ready or fails digest
#       verification, run <populate-cmd> with METAL_CACHE_DIR=<staging-dir>, verify
#       liblzfse.so and Metal.xctoolchain exist inside <staging-dir>, record .sha256,
#       atomically swap into place, mark .ready, and prune stale keys (keeping the 2 newest
#       other keys and dropping keys unused >3 days). Prints the ready cache directory path.
#   metal-xctoolchain-cache.sh --self-test
#       Run deterministic mock cache-miss, cache-hit, tamper, pruning, and key validation checks.
#
# Environment:
#   INIX_NODE_CACHE   Optional opt-in shared node cache root. When unset, defaults to a
#                     job-local folder (${INIX_HOME:-${RUNNER_TEMP:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}}}/cache)
#                     per scripts/ci/common-transport.sh cross-trust-boundary policy.
#                     Entries live under <cache-base>/inix-metal-xctoolchain/<pin-key>.
#   INIX_HOME         Fallback cache root parent when INIX_NODE_CACHE is set but not writable.
#   INIX_CACHE_WAIT   flock wait timeout in seconds (default: 900).
set -euo pipefail

cache_base() {
  printf '%s\n' "${INIX_NODE_CACHE:-${INIX_HOME:-${RUNNER_TEMP:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}}}/cache}"
}

cache_root_ro() {
  printf '%s/inix-metal-xctoolchain\n' "$(cache_base)"
}

cache_root() {
  local c
  c="$(cache_root_ro)"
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
  local c
  c="$(cache_root_ro)"
  if [ ! -d "$c" ] && [ -n "${INIX_HOME:-}" ] && [ -d "${INIX_HOME}/cache/inix-metal-xctoolchain" ]; then
    c="${INIX_HOME}/cache/inix-metal-xctoolchain"
  fi
  printf '%s/%s\n' "$c" "$key"
}

validate_key() {
  local key="$1"
  if [[ ! "$key" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || [[ "$key" == *.tmp ]]; then
    echo "metal-xctoolchain-cache: invalid pin-key '$key'" >&2
    return 2
  fi
}

write_manifest() {
  local d="$1"
  (
    cd "$d"
    LC_ALL=C find liblzfse.so Metal.xctoolchain -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum
  ) > "$d/.sha256"
}

is_ready() {
  local d="$1"
  [ -f "$d/.ready" ] && [ -f "$d/.sha256" ] && [ -f "$d/liblzfse.so" ] && [ -d "$d/Metal.xctoolchain" ] || return 1
  (
    cd "$d"
    sha256sum -c --status .sha256
  ) 2>/dev/null
}

prune_old() {
  local root="$1"
  local keep="$2"
  local keep_real kept=0 entry p cand
  keep_real="$(realpath -m "$keep")"

  # Keep the 2 newest other ready entries; drop older ones and any unused >3 days.
  while IFS= read -r -d '' entry; do
    p="${entry#* }"
    cand="${p%/.ready}"
    if [ "$(realpath -m "$cand")" = "$keep_real" ]; then
      continue
    fi
    kept=$((kept + 1))
    if [ "$kept" -gt 2 ]; then
      chmod -R u+w "$cand" 2>/dev/null || true
      rm -rf "$cand"
    fi
  done < <(find "$root" -mindepth 2 -maxdepth 2 -name .ready -printf '%T@ %p\0' 2>/dev/null | sort -z -rn)

  while IFS= read -r -d '' p; do
    cand="${p%/.ready}"
    if [ "$(realpath -m "$cand")" = "$keep_real" ]; then
      continue
    fi
    if [ -d "$cand" ]; then
      chmod -R u+w "$cand" 2>/dev/null || true
      rm -rf "$cand"
    fi
  done < <(find "$root" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 -print0 2>/dev/null)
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

  local root dest wait_s hit=0
  root="$(cache_root)"
  dest="${root}/${key}"
  wait_s="${INIX_CACHE_WAIT:-900}"

  # Fast path under shared lock so readers do not observe an atomic swap mid-flight.
  if [ -r "${root}/.lock" ]; then
    if ( exec 9<"${root}/.lock" && flock -s -w "$wait_s" 9 && is_ready "$dest" ); then
      hit=1
    fi
  elif is_ready "$dest"; then
    hit=1
  fi

  if [ "$hit" -eq 0 ]; then
    (
      exec 9>"${root}/.lock"
      flock -x -w "$wait_s" 9 || {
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
        write_manifest "${dest}.tmp"
        : > "${dest}.tmp/.ready"
        if [ -e "$dest" ]; then
          local old="${dest}.old.$$"
          rm -rf "$old"
          mv "$dest" "$old"
          mv "${dest}.tmp" "$dest"
          chmod -R u+w "$old" 2>/dev/null || true
          rm -rf "$old"
        else
          mv "${dest}.tmp" "$dest"
        fi
        prune_old "$root" "$dest"
      fi
    )
  fi

  touch "$dest/.ready" 2>/dev/null || true
  printf '%s\n' "$dest"
}

self_test() {
  local tmp count_file d1 d2 d3 d_sp st out_status
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN

  count_file="${tmp}/calls"
  : > "$count_file"

  # 0. Default cache root is job-local (never /var/cache/ci-pkg) when INIX_NODE_CACHE is unset
  out_status="$(env -u INIX_NODE_CACHE INIX_HOME="$tmp/job-home" "$0" dir "pin-local")"
  if [ "$out_status" != "$tmp/job-home/cache/inix-metal-xctoolchain/pin-local" ]; then
    echo "FAIL: expected job-local default dir, got '$out_status'" >&2
    return 1
  fi

  # 1. Miss on empty cache
  set +e
  out_status="$(INIX_NODE_CACHE="$tmp/cache" "$0" status "test-pin-1")"
  st=$?
  set -e
  if [ "$st" -ne 1 ] || [[ "$out_status" != miss\ * ]]; then
    echo "FAIL: expected status miss (rc=1), got rc=$st out='$out_status'" >&2
    return 1
  fi

  # 2. Cold ensure populates cache once and writes .sha256
  d1="$(INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-1" -- bash -c '
    echo call >> "'"$count_file"'"
    mkdir -p "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin"
    printf "fake-lzfse\n" > "$METAL_CACHE_DIR/liblzfse.so"
    printf "fake-metal\n" > "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin/metal"
  ')"
  if [ ! -f "$d1/.ready" ] || [ ! -f "$d1/.sha256" ] || [ ! -f "$d1/liblzfse.so" ] || [ ! -d "$d1/Metal.xctoolchain" ]; then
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

  # 5. Tampered cache entry is rejected by status and repaired by ensure
  printf "tampered\n" > "$d1/liblzfse.so"
  set +e
  out_status="$(INIX_NODE_CACHE="$tmp/cache" "$0" status "test-pin-1")"
  st=$?
  set -e
  if [ "$st" -ne 1 ] || [[ "$out_status" != miss\ * ]]; then
    echo "FAIL: expected tampered entry to report miss, got rc=$st out='$out_status'" >&2
    return 1
  fi
  d3="$(INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-1" -- bash -c '
    echo call >> "'"$count_file"'"
    mkdir -p "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin"
    printf "repaired-lzfse\n" > "$METAL_CACHE_DIR/liblzfse.so"
    printf "fake-metal\n" > "$METAL_CACHE_DIR/Metal.xctoolchain/usr/bin/metal"
  ')"
  if [ "$(wc -l < "$count_file" | tr -d ' ')" != "2" ] || [ "$(cat "$d3/liblzfse.so")" != "repaired-lzfse" ]; then
    echo "FAIL: tampered entry was not re-populated cleanly" >&2
    return 1
  fi

  # 6. Spaces in root path and regex metacharacters in key during pruning
  local sp_root="$tmp/cache with spaces"
  for k in "pin.1.0" "pinX1X0" "pin-other-a" "pin-other-b"; do
    d_sp="$(INIX_NODE_CACHE="$sp_root" "$0" ensure "$k" -- bash -c '
      mkdir -p "$METAL_CACHE_DIR/Metal.xctoolchain"
      printf "so\n" > "$METAL_CACHE_DIR/liblzfse.so"
    ')"
    sleep 0.05
  done
  if [ ! -f "$sp_root/inix-metal-xctoolchain/pin-other-b/.ready" ]; then
    echo "FAIL: newest key missing in root with spaces" >&2
    return 1
  fi

  # 7. Incomplete populate fails cleanly and leaves no .ready marker
  if INIX_NODE_CACHE="$tmp/cache" "$0" ensure "test-pin-bad" -- bash -c 'printf "only-so\n" > "$METAL_CACHE_DIR/liblzfse.so"' >/dev/null 2>&1; then
    echo "FAIL: incomplete populate should have failed" >&2
    return 1
  fi
  if [ -e "$tmp/cache/inix-metal-xctoolchain/test-pin-bad/.ready" ]; then
    echo "FAIL: incomplete populate left .ready marker" >&2
    return 1
  fi

  # 8. Invalid keys rejected (.., .lock, leading dot, .tmp suffix)
  for badk in "../bad" ".." "." ".lock" ".hidden" "staging.tmp"; do
    if INIX_NODE_CACHE="$tmp/cache" "$0" ensure "$badk" -- true >/dev/null 2>&1; then
      echo "FAIL: invalid key '$badk' should have been rejected" >&2
      return 1
    fi
  done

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
    sed -n '2,28p' "$0" >&2
    exit 2
    ;;
esac
