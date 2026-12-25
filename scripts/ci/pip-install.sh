#!/bin/sh
# mo-v3vqcw: install hash-pinned Python packages into a folder.   sh scripts/ci/pip-install.sh TARGET REQUIREMENTS [PIP OPTION...]
# A runner without pip gets the pip that scripts/ci/xcode-inputs.sh pins, checked before it runs.
set -eu
[ $# -ge 2 ] || { sed -n 2,3p "$0" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd); target=$1; req=$2; shift 2
if python3 -m pip --version >/dev/null 2>&1; then set -- python3 -m pip install "$@"
else
  url=$(sed -n 's/^PIP_URL=//p' "$here/xcode-inputs.sh"); sha=$(sed -n 's/^PIP_SHA=//p' "$here/xcode-inputs.sh")
  [ -n "$url" ] && [ "${#sha}" -eq 64 ] || { echo "pip-install: no pinned pip in xcode-inputs.sh" >&2; exit 1; }
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/pip-install.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
  curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp/pip.pyz" "$url"; echo "$sha  $tmp/pip.pyz" | sha256sum -c - >&2
  set -- python3 "$tmp/pip.pyz" install "$@"
fi
"$@" --quiet --break-system-packages --require-hashes --target "$target" -r "$req"
