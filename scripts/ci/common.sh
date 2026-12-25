# INIX-433: build-affecting helpers shared by the input recipes (sourced by xcode-, toolchains-, x1-, texture- and, since 13.INIX-638, lld-inputs.sh).
# The caller sets ROOT (its own folder, so two recipes never share files), NAME (artefact name) and key (a function).
# mo-k8cor3: runtime/registry transport plumbing (REG, need_reg, ORAS_URL/ORAS_SHA, oras, REF, exists, pack_push, pull_unpack) lives in
# common-transport.sh (sourced below, NOT hashed into cache keys).
# 13.INIX-638: the one curl of the input recipes. Bounded retries on any error, a connection reset or a 5xx included (--retry-all-errors): at most 6 tries,
# 5 s apart, each one at most 30 s to connect and INIX_FETCH_MAX_TIME s in all (default 1800), so one call ends within 6 x 1800 s plus 25 s of delay. A retry starts the file afresh.
# INIX_FETCH_RETRY_DELAY exists for scripts/ci/selftest_fetch.py only.
fetch() {  # URL OUT
  curl -fsSL --retry 5 --retry-all-errors --retry-delay "${INIX_FETCH_RETRY_DELAY:-5}" --connect-timeout 30 --max-time "${INIX_FETCH_MAX_TIME:-1800}" -o "$2" "$1"
}
get() {  # URL SHA OUT: fetch with a sha256 check, skipped when OUT is already there
  [ -f "$3" ] && echo "$2  $3" | sha256sum -c - >/dev/null 2>&1 && return 0
  fetch "$1" "$3.part"; echo "$2  $3.part" | sha256sum -c - >&2; mv "$3.part" "$3"
}
untar() {  # ARCHIVE DEST: tar when xz exists, else Python's tarfile
  mkdir -p "$2"
  if command -v xz >/dev/null 2>&1 || [ "${1%.gz}" != "$1" ]; then tar -xf "$1" -C "$2"; else python3 -I -c 'import sys,tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter="tar")' "$1" "$2"; fi
}
# mo-k8cor3: emit shell recipe file(s) (or stdin when no args) with full-line #-comments (preserving #! shebangs) and blank lines removed,
# so comment-only edits in recipe scripts and common.sh do not invalidate CI cache keys.
hash_recipe_files() {
  for _f in "$@"; do
    [ -f "$_f" ] || { echo "hash_recipe_files: missing file: $_f" >&2; unset _f; return 1; }
  done
  unset _f
  sed '/^[[:space:]]*#[^!]/d; /^[[:space:]]*#$/d; /^[[:space:]]*$/d' "$@"
}
_common_dir=
_common_real=
if [ -n "${HERE:-}" ] && [ -f "$HERE/common-transport.sh" ]; then
  _common_dir=$HERE
elif [ -n "${HERE:-}" ] && [ -L "$HERE/common.sh" ]; then
  _common_real=$(dirname "$(realpath "$HERE/common.sh" 2>/dev/null || echo "$HERE/common.sh")")
  [ ! -f "$_common_real/common-transport.sh" ] || _common_dir=$_common_real
elif [ -n "${REPO:-}" ] && [ -f "$REPO/scripts/ci/common-transport.sh" ]; then
  _common_dir=$REPO/scripts/ci
elif [ -n "${BASH_SOURCE:-}" ]; then
  _common_real=$(dirname "$(realpath "$BASH_SOURCE" 2>/dev/null || echo "$BASH_SOURCE")")
  [ ! -f "$_common_real/common-transport.sh" ] || _common_dir=$_common_real
else
  _common_self=$(realpath "${SELF:-$0}" 2>/dev/null || echo "${SELF:-$0}")
  _common_probe=$(dirname "$_common_self")
  while [ "$_common_probe" != "/" ] && [ "$_common_probe" != "." ]; do
    if [ -f "$_common_probe/scripts/ci/common-transport.sh" ]; then
      _common_dir=$_common_probe/scripts/ci
      break
    fi
    _common_probe=$(dirname "$_common_probe")
  done
  unset _common_self _common_probe
fi
[ -z "$_common_dir" ] || . "$_common_dir/common-transport.sh"
unset _common_dir _common_real
