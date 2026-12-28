#!/bin/sh
# 13.INIX-689: usage: oras-replica-install.sh ROOT...   put scripts/ci/oras-replica.sh in as ROOT/bin/oras, the pinned real oras beside it as ROOT/bin/oras.real.
# The pin (ORAS_URL, ORAS_SHA) is read from common.sh, not copied. Not hashed by any key(): see oras-replica.sh.
# 10.INIX-858: setup.sh runs up to six of these at once on one download folder. The archive is fetched and the binary extracted once, under a lock, into
# a new file that is then renamed into place; every copy into a ROOT is written to a temporary name and renamed too. Before, each install extracted
# again over the shared binary while others copied it: a short oras.real ("Segmentation fault", then "replica could not serve" and the same broken
# binary on the primary; runs 44058650405, 44072859671, 44034357158). Test: scripts/ci/selftest_oras_install.py.
set -eu
HERE=$(dirname "$(realpath "$0")")
. "$HERE/common.sh"
D=${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/oras-dl
case $(uname -m) in aarch64|arm64) D=$D-arm64 ;; esac
mkdir -p "$D"
(
  exec 8>"$D/.lock"; flock -w 600 8 || { echo "oras-replica-install: $D/.lock held for 10 minutes" >&2; exit 1; }
  [ -f "$D/oras.tgz" ] || { fetch "$ORAS_URL" "$D/oras.tgz.part"; echo "$ORAS_SHA  $D/oras.tgz.part" | sha256sum -c - >&2; mv "$D/oras.tgz.part" "$D/oras.tgz"; }
  # oras.ok: the binary beside it is whole (an older install's oras, extracted without the lock, is not trusted)
  if [ ! -f "$D/oras.ok" ] || [ ! -x "$D/oras" ]; then
    rm -rf "$D/x.$$"; mkdir "$D/x.$$"; tar -xzf "$D/oras.tgz" -C "$D/x.$$" oras; chmod +x "$D/x.$$/oras"
    mv -f "$D/x.$$/oras" "$D/oras"; rmdir "$D/x.$$"; : > "$D/oras.ok"
  fi
)
for r in "$@"; do
  mkdir -p "$r/bin"
  cp "$D/oras" "$r/bin/.oras.real.$$"; chmod +x "$r/bin/.oras.real.$$"; mv -f "$r/bin/.oras.real.$$" "$r/bin/oras.real"
  cp "$HERE/oras-replica.sh" "$r/bin/.oras.$$"; chmod +x "$r/bin/.oras.$$"; mv -f "$r/bin/.oras.$$" "$r/bin/oras"
  # 10.INIX-872: the shim's host probe (blob-fetch.sh --rate), so that oras reads from the host blob-fetch measured faster
  cp "$HERE/../../.github/actions/setup/blob-fetch.sh" "$r/bin/.rate.$$"; mv -f "$r/bin/.rate.$$" "$r/bin/registry-rate.sh"
  # 10.INIX-894: the shim's credential refresh for a write (see oras-replica.sh)
  cp "$HERE/registry-credential.sh" "$r/bin/.cred.$$"; chmod +x "$r/bin/.cred.$$"; mv -f "$r/bin/.cred.$$" "$r/bin/registry-credential.sh"
  # 13.INIX-905: the shim's idle watchdog for pulls (see oras-replica.sh)
  cp "$HERE/oras-replica-idle.py" "$r/bin/.idle.$$"; mv -f "$r/bin/.idle.$$" "$r/bin/oras-replica-idle.py"
  echo "oras shim installed in $r/bin"
done
