#!/bin/bash
# 14.INIX-922: install idb on the Mac oracle runner, for one job, under DIR (the only place it writes). The release is the pinned consumer release
# (pinned consumer release): idb_companion v1.6.9 for macOS arm64 with its sha256, and fb-idb 1.1.7 in a venv.
# Thomas approved exactly this install on the Mac oracle runner only (25 Nov 2026). Nothing else is downloaded except fb-idb's own pip dependencies.
# Use: scripts/darwinuser/idb_install_mac.sh DIR   then   PATH="DIR/companion:DIR/venv/bin:$PATH" (the release unpacks idb_companion into DIR/companion itself)
set -eu
DIR=${1:?usage: idb_install_mac.sh DIR}
COMPANION_URL=https://github.com/facebook/idb/releases/download/v1.6.9/idb-companion.macos-arm64.tar.gz
COMPANION_SHA256=4b3ab4a8268dfb3c11d7b4ca929018b39e9ef51151e97f2af68fa2fc111c558b # gitleaks:allow (public release checksum)
FB_IDB=1.1.7
[ "$(uname -s)" = Darwin ] || { echo "idb_install_mac: this runs on the Mac oracle runner only" >&2; exit 2; }
rm -rf "${DIR:?}"; mkdir -p "$DIR/companion"
curl -fsSL --retry 3 --max-time 300 -o "$DIR/companion.tar.gz" "$COMPANION_URL"
echo "$COMPANION_SHA256  $DIR/companion.tar.gz" | shasum -a 256 -c -
tar -xzf "$DIR/companion.tar.gz" -C "$DIR/companion"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install --disable-pip-version-check --quiet "fb-idb==$FB_IDB"
export PATH="$DIR/companion:$DIR/venv/bin:$PATH"
command -v idb_companion >/dev/null || { echo "idb_install_mac: no idb_companion in the release (looked in $DIR/companion)" >&2; ls -R "$DIR/companion" | head -20 >&2; exit 3; }
echo "idb_install_mac: companion $(idb_companion --version 2>&1 | head -1), fb-idb $("$DIR/venv/bin/pip" show fb-idb | sed -n 's/^Version: //p'), python $("$DIR/venv/bin/python" --version 2>&1)"
