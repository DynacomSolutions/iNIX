#!/bin/sh
# 10.INIX-760: the pinned qemu-aarch64 (qemu 11.1.3 linux-user with the iNIX patches in scripts/darwinuser/qemu/patches) and the dxtrap TCG plugin that dxrun
# runs under on an x86_64 pod, as one registry artefact keyed by a hash of the recipe, the patches and the plugin source.
# 10.INIX-778: also machbroker (scripts/darwinuser/machbroker, static, CGO off), the cross-process Mach port broker of a booted simulator device,
# which sim-launch starts; the org runner image has no Go, so it is built here with a pinned Go toolchain (the one ci.yml installs).
# Usage: dxqemu-inputs.sh key | exists | build | push | pull [DEST] | env [DEST]     (ROOT = $INIX_DXQEMU_ROOT, default $CI_SCRATCH/dxqemu-inputs, else /tmp/ci/dxqemu-inputs)
#   build  qemu from the sha256-pinned tarball through scripts/darwinuser/qemu/build.sh (ninja from its pinned PyPI wheel when the pod has none), then dxtrap.so
#          against that qemu's qemu-plugin.h, then machbroker; gives ROOT/dxqemu/{bin/qemu-aarch64,bin/machbroker,lib/dxtrap.so,BUILDINFO}
#   pull   restore dxqemu/ to DEST (default ROOT/dxqemu) and check the binary against BUILDINFO
#   env    exports QEMU (run.sh, dxrun's DXRUN_QEMU) and INIX_DXTRAP for DEST
# Runtime needs: glibc and libglib-2.0.so.0 (the org runner image has both). Nothing Apple-made is in this artefact.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser
ROOT=${INIX_DXQEMU_ROOT:-${CI_SCRATCH:-/tmp/ci}/dxqemu-inputs}; NAME=inix-dxqemu-inputs
. "$HERE/common.sh"
. "$HERE/linux-host.sh"
# CPUs the pod may use: the cgroup quota (cpu.max), not nproc, which counts the node's
ncpu() { n=$(nproc); q=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo max); case $q in max*) ;; *) c=$(( (${q% *} + ${q#* } - 1) / ${q#* } )); [ "$c" -ge "$n" ] || n=$c ;; esac; echo "$n"; }
NINJA_URL=https://files.pythonhosted.org/packages/6e/53/ebfed7b689c338dd8ebeec9c0730c8d56821292f14e2536e5f3ef1a05744/ninja-1.13.2-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
NINJA_SHA=65a24341b5ac09fcadcc37082660be40a94174e51a937fabf6e2cae26225fa2c
# qemu's configure makes a venv with pip (python/scripts/mkvenv.py) and wants setuptools and wheel; the org runner image's Python has none of them nor ensurepip. The wheels are
# pure Python, unzipped onto PYTHONPATH for configure, so mkvenv finds both and needs no ensurepip.
PIPW_URL=https://files.pythonhosted.org/packages/07/25/ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/pip-26.3-py3-none-any.whl
PIPW_SHA=f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13
STW_URL=https://files.pythonhosted.org/packages/ef/55/6dc6d6bb953bdfc52519a0059592c52b6e3b8ad51cf8256dffceb55b0610/setuptools-84.2.1-py3-none-any.whl
STW_SHA=ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2
WHW_URL=https://files.pythonhosted.org/packages/2e/29/69cfbb602cd91690c55d38ba9fe53e6a7e76a6fa647bf38f19c138d25449/wheel-0.48.0-py3-none-any.whl
WHW_SHA=3217dcc807155e45db462d7ef2431f5ddda0d7273b700d05a67b271ceb1287ab
if [ "$linux_arch" = aarch64 ]; then
  NINJA_URL=https://files.pythonhosted.org/packages/35/54/7368ce188625e39acc03ee362bb86cc9bfa6ad15e25c50889ae36e2889b3/ninja-1.13.2-py3-none-manylinux2014_aarch64.manylinux_2_17_aarch64.whl
  NINJA_SHA=d775a5e43e9088f507a6250d57fcf5678eb31268c545feb5064ffeee33735622
fi
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh" "$HERE/linux-host.sh"; cat "$DU/qemu/build.sh" "$DU"/qemu/patches/*.patch "$DU/dxtrap/build.sh" "$DU/dxtrap/dxtrap.c" "$DU/machbroker/main.go" "$DU/machbroker/broker.go"; } | sha256sum | cut -c1-32; }
dest() { echo "${1:-$ROOT/dxqemu}"; }

# Native ARM64 sessions need the broker alone. Go is optional on the
# consumer runner, so use the same checksum-verified fallback as the bundle.
build_broker() {
  mkdir -p "$ROOT/dl" "$ROOT/tools"
  # 10.INIX-778: machbroker from its two source files alone (standard library only), in a module of its own so go.mod's requirements do not reach it
  GO=go; command -v go >/dev/null 2>&1 || { get "$GO_URL" "$GO_SHA" "$ROOT/dl/go.tgz"; untar "$ROOT/dl/go.tgz" "$ROOT/tools"; GO=$ROOT/tools/go/bin/go; }
  rm -rf "$ROOT/work/machbroker"; mkdir -p "$ROOT/work/machbroker" "$ROOT/work/gocache" "$ROOT/work/gotmp"
  cp "$DU/machbroker/main.go" "$DU/machbroker/broker.go" "$ROOT/work/machbroker/"; printf 'module machbroker\n\ngo 1.20\n' > "$ROOT/work/machbroker/go.mod"
  (cd "$ROOT/work/machbroker" && CGO_ENABLED=0 GOFLAGS=-trimpath GOCACHE="$ROOT/work/gocache" GOPATH="$ROOT/work/gopath" GOTMPDIR="$ROOT/work/gotmp" GOTOOLCHAIN=local "$GO" build -ldflags=-s -o "$1" .)
}

case "${1:-}" in
broker) build_broker "${2:?expected a machbroker output path}" ;;
key) key ;;
exists) exists ;;
env) D=$(dest "${2:-}"); echo "export QEMU='$D/bin/qemu-aarch64' INIX_DXTRAP='$D/lib/dxtrap.so' INIX_MACHBROKER='$D/bin/machbroker'" ;;
build)
  mkdir -p "$ROOT/dl" "$ROOT/tools"
  if ! command -v ninja >/dev/null 2>&1; then
    # the wheel is a zip holding the static ninja binary at ninja-1.13.2.data/scripts/ninja
    get "$NINJA_URL" "$NINJA_SHA" "$ROOT/dl/ninja.whl"
    python3 -I -c 'import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); open(sys.argv[2], "wb").write(z.read("ninja-1.13.2.data/scripts/ninja"))' "$ROOT/dl/ninja.whl" "$ROOT/tools/ninja"
    chmod +x "$ROOT/tools/ninja"; export PATH="$ROOT/tools:$PATH"
  fi
  if ! python3 -c 'from importlib.util import find_spec as f; import sys; sys.exit(not (f("pip") and f("setuptools") and f("wheel")))' 2>/dev/null; then
    get "$PIPW_URL" "$PIPW_SHA" "$ROOT/dl/pip.whl"; get "$STW_URL" "$STW_SHA" "$ROOT/dl/setuptools.whl"; get "$WHW_URL" "$WHW_SHA" "$ROOT/dl/wheel.whl"
    rm -rf "$ROOT/pyboot"; for w in pip setuptools wheel; do python3 -I -m zipfile -e "$ROOT/dl/$w.whl" "$ROOT/pyboot"; done
    export PYTHONPATH="$ROOT/pyboot${PYTHONPATH:+:$PYTHONPATH}"
  fi
  D=$ROOT/dxqemu; rm -rf "$D"
  JOBS=${JOBS:-$(ncpu)} sh "$DU/qemu/build.sh" "$D" "$ROOT/work"
  rm -rf "$D/share"; strip "$D/bin/qemu-aarch64" 2>/dev/null || true
  mkdir -p "$D/lib"
  CPATH="$D/include${CPATH:+:$CPATH}" sh "$DU/dxtrap/build.sh" "$D/lib/dxtrap.so"
  build_broker "$D/bin/machbroker"
  # BUILDINFO from build.sh names the unstripped binary; record what is shipped
  sed -i '/^bin /d' "$D/BUILDINFO"
  { echo "bin qemu-aarch64 $(sha256sum "$D/bin/qemu-aarch64" | cut -d' ' -f1)"; echo "bin machbroker $(sha256sum "$D/bin/machbroker" | cut -d' ' -f1)"; echo "lib dxtrap.so $(sha256sum "$D/lib/dxtrap.so" | cut -d' ' -f1)"; echo "key $(key)"; } >> "$D/BUILDINFO"
  "$D/bin/qemu-aarch64" --version | head -n 1
  rm -rf "$ROOT/work" "$ROOT/dl" "$ROOT/pyboot" "$ROOT/tools/go" ;;
push) pack_push application/vnd.inix.dxqemu-inputs.v1.tar+gzip dxqemu ;;
pull)
  D=$(dest "${2:-}")
  if [ ! -x "$D/bin/qemu-aarch64" ] || ! grep -q "^key $(key)\$" "$D/BUILDINFO" 2>/dev/null; then
    mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2
    rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull" "$D"; mv "$D.new/dxqemu" "$D"; rm -rf "$D.new"
  fi
  for f in bin/qemu-aarch64 bin/machbroker lib/dxtrap.so; do
    want=$(awk -v n="${f##*/}" '($1 == "bin" || $1 == "lib") && $2 == n {print $3}' "$D/BUILDINFO")
    [ "$(sha256sum "$D/$f" | cut -d' ' -f1)" = "$want" ] || { echo "dxqemu: $f does not match BUILDINFO" >&2; exit 1; }
  done ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
