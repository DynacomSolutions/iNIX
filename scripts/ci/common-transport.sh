# mo-k8cor3: runtime and registry transport plumbing for CI input recipes.
# Sourced by scripts/ci/common.sh; deliberately NOT hashed by any recipe's key().
# Edits to registry hosts, env vars (INIX_CI_REGISTRY, INIX_CI_REGISTRY_READ, CI_REGISTRY_CACHE,
# REGISTRY_USER, REGISTRY_PASSWORD), oras pin/login/push/pull flags, or REF/exists/pack_push/pull_unpack
# do not invalidate CI artefact cache keys.
REG=${INIX_CI_REGISTRY:-${CI_REGISTRY_CACHE:-}}
need_reg() { [ -n "$REG" ] || { echo "ci: INIX_CI_REGISTRY is not set (set INIX_CI_REGISTRY / CI_REGISTRY_CACHE or use --local-root)" >&2; exit 2; }; }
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
plain_flag() { ! registry_plain_http "$1" || echo --plain-http; }
# mo-v3vqcw: the unpacked roots stay in the folder of this job unless the workflow names a node cache in INIX_NODE_CACHE. A folder that jobs of different trust can write is
# not a cache but a way from a pull request into main: the recipes trust a tree that has a .ready file. (Set here, because the recipe files are hashed into their keys.)
node_cache=${INIX_NODE_CACHE:-${INIX_HOME:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}}/cache}
: "${INIX_XCODE_CACHE:=$node_cache/inix-xcode}" "${INIX_DXROOT_CACHE:=$node_cache/inix-dxroot}" "${INIX_SIMROOT_CACHE:=$node_cache/inix-simroot}"
: "${INIX_SIMROOT_TRIM_CACHE:=$node_cache/inix-simroot-trim}" "${INIX_SIMRT_CACHE:=$node_cache/inix-simrt}"
# mo-v3vqcw: `sh` has no pipefail on every pool, so in `tar -cf - ... | gzip` a failed tar is invisible and a partial bundle would be pushed under a content key.
# Every recipe sources this file: a tar that fails to create an archive leaves a mark, and oras() then refuses the push of this process.
tar() {
  command tar "$@" && return 0
  tar_rc=$?
  for tar_a in "$@"; do case $tar_a in -cf | -czf | -cJf) mkdir -p "$ROOT" && : > "$ROOT/.tar-failed.$$" ;; esac; done
  return "$tar_rc"
}
ORAS_URL=https://github.com/oras-project/oras/releases/download/v1.3.4/oras_1.3.4_linux_amd64.tar.gz
ORAS_SHA=f27adb935022d94df8dc77719c322dda592c78a0d57a6f7dcdd8d900b248c454
case $(uname -m) in
  aarch64|arm64)
    ORAS_URL=https://github.com/oras-project/oras/releases/download/v1.3.4/oras_1.3.4_linux_arm64.tar.gz
    ORAS_SHA=15702c6e3a4a56a8bd8ac5c17efdbcab56d9bada661ccbcf017f5b10c1d89399 ;;
esac
oras() {
  if [ ! -x "$ROOT/bin/oras" ]; then
    mkdir -p "$ROOT/bin" "$ROOT/dl"; get "$ORAS_URL" "$ORAS_SHA" "$ROOT/dl/oras.tgz"; tar -xzf "$ROOT/dl/oras.tgz" -C "$ROOT/bin" oras
  fi
  # pods of the org pool carry REGISTRY_USER and REGISTRY_PASSWORD (a scoped account that may write under ci/)
  if [ -n "${REGISTRY_USER:-}" ] && [ ! -f "$ROOT/.logged-in" ]; then
    need_reg
    printf %s "$REGISTRY_PASSWORD" | "$ROOT/bin/oras" login $(plain_flag "$REG") -u "$REGISTRY_USER" --password-stdin "$REG" >&2 && : > "$ROOT/.logged-in"
  fi
  if [ "${1:-}" = push ] && [ -f "$ROOT/.tar-failed.$$" ]; then echo "ci: tar failed while it made an archive, so nothing is pushed" >&2; return 1; fi
  if ! registry_plain_http "$REG"; then
    oras_n=$#
    while [ "$oras_n" -gt 0 ]; do case $1 in --plain-http) ;; *) set -- "$@" "$1" ;; esac; shift; oras_n=$((oras_n - 1)); done
  fi
  "$ROOT/bin/oras" "$@"
}
REF() { need_reg; echo "$REG/ci/$NAME:$(key)"; }
exists() { oras manifest fetch --plain-http "$(REF)" >/dev/null; }
pack_push() {  # TYPE PATH...: PATHs are relative to ROOT
  t=$1; shift; tar -C "$ROOT" -cf - "$@" | gzip -1 > "$ROOT/bundle.tgz"; (cd "$ROOT" && oras push --plain-http "$(REF)" "bundle.tgz:$t"); rm -f "$ROOT/bundle.tgz"
}
pull_unpack() { mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$ROOT"; rm -rf "$ROOT/pull"; }
