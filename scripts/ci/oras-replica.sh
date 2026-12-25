#!/bin/sh
# 13.INIX-689: oras shim. Installed as $ROOT/bin/oras (the real binary beside it as oras.real) by oras-replica-install.sh, so every `oras` call of the input recipes
# (common.sh runs "$ROOT/bin/oras" and downloads only when it is missing) passes here. Deliberately outside every inputs script's key() hash list: changing it changes no bundle key.
#   reads  (pull, manifest fetch*, blob fetch*, repo ls|tags, resolve, discover): sent to the pull-through replica on the CI node, the host rewritten in the arguments,
#          logged in with the same REGISTRY_USER/REGISTRY_PASSWORD. On ANY failure (miss, timeout, unreachable, login refused) one log line, then the same call on the primary.
#   writes (push, attach, tag, copy, login, anything else): unchanged, primary only. The replica is read-only and is never written.
# 10.INIX-894: a write (push, attach, tag) to the primary logs in again right before the call, into an auth file of this call only (--registry-config), so it no
# longer depends on the shared ~/.docker/config.json and common.sh's $ROOT/.logged-in marker (one login per ROOT, never repeated). Run 45022883114 (job 137209442368) of
# #992: .cluster #3142 removed the pool account at 14:49 GMT, the dxroot push at 14:20 worked, the simroot push at about 17:38 got "401 Unauthorized" on HEAD manifests
# and the job never logged in again. On a default-branch run (INIX_CI_PR_PREFIX empty) with RUNWARDEN_RELEASE_LOGIN_URL and the OIDC variables set, registry-credential.sh
# (installed beside this shim) first trades the job's OIDC token for a fresh release credential. If that fails, one log line and the REGISTRY_USER/REGISTRY_PASSWORD of the
# environment are used. If the fresh login itself fails, one log line and the write runs with the shared config, as before. Reads, copy (its source may be another
# registry, which a primary-only auth file would refuse; no recipe calls it) and a call without REGISTRY_USER are unchanged.
# Test: scripts/ci/selftest_relogin894.py.
# 10.INIX-898: registry retention keeps only the newest plain tags of a repo, so ci/NAME:KEY of a bundle can be gone while main still uses that key. Main's protect step
# also tags every bundle as ci/NAME:0.0.0-KEY (same digest), and retention keeps those. So a read (pull, manifest fetch, resolve) of PRIMARY/ci/NAME:KEY (KEY is 32 lowercase
# hex characters) tries PRIMARY/ci/NAME:0.0.0-KEY first and, on any failure, the plain tag as before (a pull request key has no protected tag). Test: scripts/ci/selftest_keeptag898.py.
# 13.INIX-905: a pull or blob fetch that writes to -o/--output runs under scripts/ci/oras-replica-idle.py (installed beside this shim, started with exec).
# It kills the call after INIX_ORAS_PULL_IDLE seconds (default 120, 0 for no limit) in which the bytes at that path did not change.
# It logs one line per read: seconds, try, result. The replica gets one try (a stall is a failure, so the fallback below runs). The primary gets two.
# Without the helper or python3 the call runs as before. scripts/sdk/source_cache.py sets the limit to 0, because it has its own watchdog.
# Run 45607976205 (PR #1046): one pull of three toolchain images took 11 min in one job and 1 min in the others. Test: scripts/ci/selftest_oras_idle.py.
# INIX_CI_REGISTRY_READ is the one place for the replica host; leave empty or set to the primary host to switch the replica off.
REAL=$(dirname "$0")/oras.real
PRIMARY=${INIX_CI_REGISTRY:-${CI_REGISTRY_CACHE:-}}
[ -n "$PRIMARY" ] || { echo "ci: INIX_CI_REGISTRY is not set (set INIX_CI_REGISTRY / CI_REGISTRY_CACHE or use --local-root)" >&2; exit 2; }
REPLICA=${INIX_CI_REGISTRY_READ:-}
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
# Each of the two hosts has its own transport: PLAIN and SCHEME for the primary, R_PLAIN for the replica.
PLAIN=; SCHEME=https; R_PLAIN=
[ -z "$REPLICA" ] || ! registry_plain_http "$REPLICA" || R_PLAIN=--plain-http
if registry_plain_http "$PRIMARY"; then PLAIN=--plain-http; SCHEME=http
else
  n=$#
  while [ "$n" -gt 0 ]; do case $1 in --plain-http) ;; *) set -- "$@" "$1" ;; esac; shift; n=$((n - 1)); done
fi
# 152.654: a run that has no release login (a pull request, or a manual run off the default branch) sets INIX_CI_PR_PREFIX (dynacomsolutions/inix-pr). The pod account
# of such a run cannot write ci/inix-*, because default-branch jobs consume those images. So here a push, attach or tag of PRIMARY/ci/NAME goes to PRIMARY/PREFIX/NAME,
# and a read of PRIMARY/ci/NAME tries that first and, on any failure, PRIMARY/PREFIX/NAME (a bundle that an earlier job of the same run, or another pull request, pushed).
# The read order means a pull request never prefers its own copy over the one of main. With the variable empty (main, release runs) nothing changes.
case "${1:-}${2:+ $2}" in
push* | attach* | tag*) PRW=1; PRR= ;;
pull* | "manifest fetch"* | "blob fetch"* | resolve* | discover* | "repo tags"*) PRW=; PRR=1 ;;
*) PRW=; PRR= ;;
esac
# primary_missing REPO TAG: does the primary itself say that the tag does not exist? Only the error of a registry counts (OCI distribution: MANIFEST_UNKNOWN or
# NAME_UNKNOWN). A proxy in front of it also answers 404 while it has no route, and then the replica must still be asked.
primary_missing() {
  p_q() { printf %s "$1" | sed 's/[\\"]/\\&/g'; }
  { [ -z "${REGISTRY_USER:-}" ] || printf 'user = "%s:%s"\n' "$(p_q "$REGISTRY_USER")" "$(p_q "${REGISTRY_PASSWORD:-}")"; } \
    | curl -K - -sS -w '\n%{http_code}' --max-time 5 \
        -H 'Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json' \
        "$SCHEME://$PRIMARY/v2/$1/manifests/$2" 2>/dev/null | tr -d '\n' | grep -Eq '"(MANIFEST|NAME)_UNKNOWN".*404$'
}
# Fast primary 404 pre-check for PR reads: when a pull request changes a bundle key, the new tag exists only under
# INIX_CI_PR_PREFIX, not ci/. Asking the pull-through replica for a missing ci/ tag stalls 19-121 s on zot before
# returning 404 (twice per bundle with the 0.0.0-KEY keep-tag pass). A quick GET to PRIMARY confirms 404 in <0.1 s
# and skips straight to INIX_CI_PR_PREFIX; any non-404 response (200, 401, network error, offline selftest) falls
# through to the normal ci/-first read so main's copy is still preferred whenever present.
pr_ci_absent_on_primary() {
  [ -n "$REPLICA" ] && [ "$REPLICA" != "$PRIMARY" ] || return 1
  command -v curl >/dev/null 2>&1 || return 1
  p_ref=
  for p_a in "$@"; do
    case $p_a in "$PRIMARY"/ci/*:*) p_ref=${p_a#"$PRIMARY"/}; break ;; esac
  done
  [ -n "$p_ref" ] || return 1
  case $p_ref in *@*) return 1 ;; esac
  p_repo=${p_ref%%:*}; p_tag=${p_ref#*:}
  primary_missing "$p_repo" "$p_tag" || return 1
  case $p_tag in *[!0-9a-f]*) ;; *)
    if [ "${#p_tag}" -eq 32 ]; then
      primary_missing "$p_repo" "0.0.0-$p_tag" || return 1
    fi ;;
  esac
  return 0
}
if [ -n "${INIX_CI_PR_PREFIX:-}" ] && [ -z "${INIX_ORAS_PR_INNER:-}" ] && { [ -n "$PRW" ] || [ -n "$PRR" ]; }; then
  export INIX_ORAS_PR_INNER=1
  if [ -n "$PRR" ] && ! pr_ci_absent_on_primary "$@"; then "$0" "$@" && exit 0; fi
  n=$#; hit=
  while [ "$n" -gt 0 ]; do
    case $1 in "$PRIMARY"/ci/*) set -- "$@" "$PRIMARY/$INIX_CI_PR_PREFIX/${1#"$PRIMARY"/ci/}"; hit=1 ;; *) set -- "$@" "$1" ;; esac
    shift; n=$((n - 1))
  done
  [ -n "$hit" ] || [ -n "$PRR" ] || { echo "ci: oras $1 has no $PRIMARY/ci/ reference to move to $INIX_CI_PR_PREFIX" >&2; }
  exec "$0" "$@"
fi
# 10.INIX-898: a read of PRIMARY/ci/NAME:KEY tries the protected PRIMARY/ci/NAME:0.0.0-KEY first (see the header). If that fails, the original call runs, so its
# result and its error message are those of the plain tag. INIX_ORAS_KEEP_INNER marks the calls of this layer.
case "${1:-}${2:+ $2}" in
pull* | "manifest fetch"* | resolve*) KT=1 ;;
*) KT= ;;
esac
kt_key() { # is $1 a plain PRIMARY/ci/NAME:KEY reference with a 32 character lowercase hex KEY?
  case $1 in "$PRIMARY"/ci/*:*) ;; *) return 1 ;; esac
  kt_r=${1#"$PRIMARY"/ci/}
  case $kt_r in *@*) return 1 ;; esac
  kt_t=${kt_r##*:}
  case $kt_t in *[!0-9a-f]*) return 1 ;; esac
  [ "${#kt_t}" -eq 32 ]
}
if [ -n "$KT" ] && [ -z "${INIX_ORAS_KEEP_INNER:-}" ]; then
  export INIX_ORAS_KEEP_INNER=1
  KT_N=0
  for a in "$@"; do kt_key "$a" && KT_N=$((KT_N + 1)); done
  if [ "$KT_N" -eq 1 ]; then
    (
      n=$#
      while [ "$n" -gt 0 ]; do
        if kt_key "$1"; then set -- "$@" "${1%:*}:0.0.0-${1##*:}"; else set -- "$@" "$1"; fi
        shift; n=$((n - 1))
      done
      "$0" "$@" 2>/dev/null
    ) && exit 0
  fi
fi
# 10.INIX-894: a write to the primary logs in again right before the call (see the header). This is the final exec path of a write: the prefix pass above has already
# moved the reference, and calls itself with INIX_ORAS_PR_INNER set.
case "${1:-}${2:+ $2}" in
push* | attach* | tag*) WRITE=1 ;;
*) WRITE= ;;
esac
if [ -n "$WRITE" ] && [ -n "${REGISTRY_USER:-}" ]; then
  W_USER=$REGISTRY_USER; W_PASS=${REGISTRY_PASSWORD:-}; W_DIR=${CI_SCRATCH:-${TMPDIR:-/tmp}}
  mkdir -p "$W_DIR" 2>/dev/null
  # 10.INIX-911: the login and the call retry while the registry cannot be reached (connection refused or reset, timeout, no host, 5xx, 429). Main run 45380283088: the
  # zot primary was down for 16 minutes after a 23 minute build, and the push of the built inputs failed at once. INIX_ORAS_WRITE_DELAYS is the list of waits in seconds
  # (default 10 20 40 80: 5 tries over about 150 s plus the tries themselves), empty for no retry. Any other error (401, 403, 404, a bad reference) is final at once.
  # w_retry LABEL CMD...: sets W_RC (exit code) and W_ERR (stderr text); it prints the stderr of CMD unless W_QUIET is set.
  W_DELAYS=${INIX_ORAS_WRITE_DELAYS-10 20 40 80}; exec 3>&1
  w_transient() { printf %s "$1" | grep -qiE 'connection refused|connection reset|no route to host|i/o timeout|timed out|timeout|no such host|temporary failure|unexpected EOF|: EOF|broken pipe|(^|[^0-9])(429|50[0234])([^0-9]|$)|too many requests'; }
  w_retry() {
    w_label=$1; shift; w_n=0; W_RC=1; W_ERR=
    for w_d in $W_DELAYS ""; do
      W_ERR=$("$@" 2>&1 >&3); W_RC=$?
      [ -n "${W_QUIET:-}" ] || [ -z "$W_ERR" ] || printf '%s\n' "$W_ERR" >&2
      [ "$W_RC" -ne 0 ] || return 0
      { [ -n "$w_d" ] && w_transient "$W_ERR"; } || return 0
      w_n=$((w_n + 1))
      echo "ci: oras $w_label failed (registry not reachable), try $w_n of $(($(echo $W_DELAYS | wc -w) + 1)) failed, next in $w_d s" >&2
      sleep "$w_d"
    done
  }
  W_AUTH=$(umask 077; mktemp "$W_DIR/oras-primary-auth.XXXXXX" 2>/dev/null) && trap 'rm -f "$W_AUTH"' EXIT || W_AUTH=
  if [ -z "$W_AUTH" ]; then
    echo "ci: fresh registry login to $PRIMARY for 'oras $1' failed: no auth file could be made in $W_DIR" >&2
  else
    if [ -z "${INIX_CI_PR_PREFIX:-}" ] && [ -n "${RUNWARDEN_RELEASE_LOGIN_URL:-}" ] && [ -n "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ] \
      && [ -n "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-}" ]; then
      W_CRED=$(umask 077; mktemp "$W_DIR/oras-credential.XXXXXX" 2>/dev/null)
      if [ -n "$W_CRED" ] && [ -f "$(dirname "$0")/registry-credential.sh" ] \
        && W_MSG=$(sh "$(dirname "$0")/registry-credential.sh" "$W_CRED" 2>&1 >/dev/null </dev/null) \
        && { IFS= read -r W_U; IFS= read -r W_P; } < "$W_CRED" && [ -n "$W_U" ] && [ -n "$W_P" ]; then
        W_USER=$W_U; W_PASS=$W_P
      else
        echo "ci: registry credential refresh failed (${W_MSG:-no helper or no credential file}); using the REGISTRY_USER of the environment" >&2
      fi
      [ -z "$W_CRED" ] || rm -f "$W_CRED"
    fi
    w_login() { printf %s "$W_PASS" | "$REAL" login $PLAIN --registry-config "$W_AUTH" -u "$W_USER" --password-stdin "$PRIMARY" >/dev/null; }
    w_push() { "$REAL" "$@" --registry-config "$W_AUTH"; }
    W_QUIET=1; w_retry login w_login; W_QUIET=
    if [ "$W_RC" -eq 0 ]; then
      w_retry "$1" w_push "$@"
      exit "$W_RC"
    fi
    echo "ci: fresh registry login to $PRIMARY for 'oras $1' failed: $(printf %s "$W_ERR" | tail -n 1 | cut -c1-200)" >&2
    rm -f "$W_AUTH"; trap - EXIT
  fi
  exec "$REAL" "$@"
fi
case "${1:-}${2:+ $2}" in
pull* | "manifest fetch"* | "blob fetch"* | "repo ls"* | "repo tags"* | resolve* | discover*) READ=1 ;;
*) READ= ;;
esac
# 13.INIX-905: WP is the -o/--output path of a pull or blob fetch (empty for any other read, or `--output -`), the one thing the idle watchdog watches.
IDLE=${INIX_ORAS_PULL_IDLE:-120}; IDLEPY=$(dirname "$0")/oras-replica-idle.py; WP=; wp_prev=
if [ -n "$READ" ]; then
  case "${1:-}${2:+ $2}" in
  pull* | "blob fetch"*)
    for wp_a in "$@"; do
      case $wp_prev in -o | --output) WP=$wp_a ;; esac
      case $wp_a in --output=*) WP=${wp_a#--output=} ;; esac
      wp_prev=$wp_a
    done ;;
  esac
  [ "$WP" != - ] || WP=
  { [ "$IDLE" != 0 ] && [ -f "$IDLEPY" ] && command -v python3 >/dev/null 2>&1; } || WP=
fi
watched() { # TRIES HOST ARGS...: replaces this shell with the idle watchdog around the real oras; the exit code is that of oras (124: the last try stalled)
  w_tries=$1; w_host=$2; shift 2
  exec python3 -I "$IDLEPY" "$IDLE" "$WP" "$(case $1 in blob) echo "blob fetch" ;; *) echo "$1" ;; esac) via $w_host" "$w_tries" -- "$REAL" "$@"
}
if [ -z "$READ" ] || [ -z "$REPLICA" ] || [ "$REPLICA" = "$PRIMARY" ]; then
  [ -z "$WP" ] || watched 2 "$PRIMARY" "$@"
  exec "$REAL" "$@"
fi
# mo-v3vqcw: the replica needs 100 to 160 s to say that a tag does not exist (it asks upstream first). The protected tag 0.0.0-KEY is only a first try: its callers read
# the plain tag KEY next. So the primary is asked first, and only its definite 404 skips the replica; the primary then gives the error. PR #1351, job 159457796501:
# four such misses took 453 s of the cold setup, and each plain tag then came from the replica in 1 to 3 s.
keep_tag_absent_on_primary() {
  command -v curl >/dev/null 2>&1 || return 1
  k_ref=
  for k_a in "$@"; do case $k_a in "$PRIMARY"/*:0.0.0-*) k_ref=${k_a#"$PRIMARY"/}; break ;; esac; done
  k_key=${k_ref##*:0.0.0-}
  case $k_ref in "" | *@*) return 1 ;; esac
  case $k_key in *[!0-9a-f]*) return 1 ;; esac
  [ "${#k_key}" -eq 32 ] && primary_missing "${k_ref%:*}" "0.0.0-$k_key"
}
if keep_tag_absent_on_primary "$@"; then
  [ -z "$WP" ] || watched 2 "$PRIMARY" "$@"
  exec "$REAL" "$@"
fi
# 10.INIX-872: a read goes to the host blob-fetch.sh measured faster on this node: the choice file INIX_REGISTRY_CHOICE (default CI_SCRATCH/registry-choice,
# "HOST REPLICA_RATE PRIMARY_RATE EPOCH", at most INIX_REGISTRY_CHOICE_TTL seconds old, default 900). With none, the first read probes once under a lock
# (registry-rate.sh, a copy of blob-fetch.sh, --rate on the largest layer of the image it pulls) and the reads beside it wait for that result. When the
# primary is the choice, the replica is not tried. Main run 44192269386 on a remote node: blob-fetch read the replica at 1.4-2.6 MB/s and the primary at 50-100 MB/s,
# and used the primary; the shim still pulled rust, swiftpm-driver, swbuild and tauri inputs from the replica, one after another, in the last 110 s.
CH=${INIX_REGISTRY_CHOICE:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/registry-choice}; TTL=${INIX_REGISTRY_CHOICE_TTL:-900}
fresh() { [ -s "$CH" ] || return 0; set -- $(cat "$CH" 2>/dev/null); [ $# -ge 4 ] && [ $(( $(date +%s) - $4 )) -lt "$TTL" ] && echo "$1"; return 0; }
PICK=$(fresh)
if [ -z "$PICK" ] && [ -f "$(dirname "$0")/registry-rate.sh" ] && mkdir -p "$(dirname "$CH")" 2>/dev/null; then
  PICK=$(
    exec 7>"$CH.lock"; flock -w 120 7 || exit 0
    p=$(fresh); [ -z "$p" ] || { echo "$p"; exit 0; }
    ref=; for a in "$@"; do case $a in "$PRIMARY"/*) ref=${a#"$PRIMARY"/}; break ;; esac; done
    [ -n "$ref" ] || exit 0
    case $ref in *@sha256:*) repo=${ref%%@*}; tag=${ref#*@} ;; *:*) repo=${ref%%:*}; tag=${ref#*:} ;; *) exit 0 ;; esac
    q() { printf %s "$1" | sed 's/[\\"]/\\&/g'; }
    dg=$({ [ -z "${REGISTRY_USER:-}" ] || printf 'user = "%s:%s"\n' "$(q "$REGISTRY_USER")" "$(q "${REGISTRY_PASSWORD:-}")"; } \
      | curl -K - -fsS --max-time 30 -H 'Accept: application/vnd.oci.image.manifest.v1+json' "$SCHEME://$PRIMARY/v2/$repo/manifests/$tag" 2>/dev/null \
      | python3 -I -c 'import json, sys; l = json.load(sys.stdin).get("layers") or []; print(max(l, key=lambda x: x["size"])["digest"] if l else "")' 2>/dev/null)
    [ -n "$dg" ] || exit 0
    REG=$PRIMARY INIX_CI_REGISTRY_READ=$REPLICA INIX_REGISTRY_CHOICE=$CH sh "$(dirname "$0")/registry-rate.sh" --rate "$repo" "$dg" >/dev/null 2>&1 || true
    fresh
  )
fi
if [ "$PICK" = "$PRIMARY" ]; then
  echo "ci: oras reads from the primary $PRIMARY, measured faster than the replica $REPLICA on this node ($(cat "$CH" 2>/dev/null))" >&2
  [ -z "$WP" ] || watched 2 "$PRIMARY" "$@"
  exec "$REAL" "$@"
fi
# 10.INIX-874: the replica's login goes to an auth file of this call only (--registry-config), never to the shared ~/.docker/config.json. Main setup
# 44240854690: six shims logged in to the replica at the same moment beside common.sh's primary logins, all rewriting that one file; one pull then found
# no credential for the replica ("basic credential not found"), fell back to the primary and took 158 s (cold 187 s > 180 s). The fallback below still
# reads the shared file, which now only the primary's logins write.
AUTH=
if [ -n "${REGISTRY_USER:-}" ]; then
  AUTH=$(mktemp "${CI_SCRATCH:-${TMPDIR:-/tmp}}/oras-replica-auth.XXXXXX" 2>/dev/null) && trap 'rm -f "$AUTH"' EXIT \
    && printf %s "$REGISTRY_PASSWORD" | "$REAL" login $R_PLAIN --registry-config "$AUTH" -u "$REGISTRY_USER" --password-stdin "$REPLICA" >&2 \
    || REPLICA_DOWN=1
fi
if [ -z "${REPLICA_DOWN:-}" ]; then
  (
    n=$#
    while [ "$n" -gt 0 ]; do
      case $1 in
      "$PRIMARY"/*) set -- "$@" "$REPLICA/${1#"$PRIMARY"/}" ;;
      --plain-http) [ -z "$R_PLAIN" ] || set -- "$@" "$1" ;;
      *) set -- "$@" "$1" ;;
      esac
      shift; n=$((n - 1))
    done
    [ -n "$PLAIN" ] || [ -z "$R_PLAIN" ] || set -- "$@" --plain-http  # it was taken out above for the primary
    [ -z "$WP" ] || watched 1 "$REPLICA" "$@" ${AUTH:+--registry-config "$AUTH"}
    exec "$REAL" "$@" ${AUTH:+--registry-config "$AUTH"}
  ) && exit 0
fi
[ -z "$AUTH" ] || { rm -f "$AUTH"; trap - EXIT; }
echo "ci: replica $REPLICA could not serve 'oras $*'; falling back to the primary $PRIMARY" >&2
[ -z "$WP" ] || watched 2 "$PRIMARY" "$@"
exec "$REAL" "$@"
