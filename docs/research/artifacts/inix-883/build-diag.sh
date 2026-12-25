#!/bin/sh
# inix-883: build qemu 11.1.3 + 0001 + 0002 + diagnostic 0900 (mmap_lock stats) in the inix pod. Scratch only.
set -eu
S=${S:?}; W=$(pwd); . "$W/scripts/ci/common.sh"
R=$S/bld; mkdir -p "$R/dl" "$R/tools"
eval "$(grep -E '^(NINJA|PIPW|STW|WHW)_(URL|SHA)=' "$W/scripts/ci/dxqemu-inputs.sh")"
get "$NINJA_URL" "$NINJA_SHA" "$R/dl/ninja.whl"
python3 -I -c 'import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); open(sys.argv[2], "wb").write(z.read("ninja-1.13.2.data/scripts/ninja"))' "$R/dl/ninja.whl" "$R/tools/ninja"
chmod +x "$R/tools/ninja"; export PATH="$R/tools:$PATH"
if ! python3 -c 'from importlib.util import find_spec as f; import sys; sys.exit(not (f("pip") and f("setuptools") and f("wheel")))' 2>/dev/null; then
  get "$PIPW_URL" "$PIPW_SHA" "$R/dl/pip.whl"; get "$STW_URL" "$STW_SHA" "$R/dl/setuptools.whl"; get "$WHW_URL" "$WHW_SHA" "$R/dl/wheel.whl"
  rm -rf "$R/pyboot"; for w in pip setuptools wheel; do python3 -I -m zipfile -e "$R/dl/$w.whl" "$R/pyboot"; done
  export PYTHONPATH="$R/pyboot"
fi
QEMU_TARBALL=$S/src/qemu-11.1.3.tar.xz JOBS=4 sh "$R/qemu/build.sh" "$R/prefix" "$R/work"
