#!/bin/sh
# mo-jd0wzg: build and run the host unit test of dxrun/vm.c (address space placement; no Darwin root needed).
#   sh scripts/darwinuser/dxrun_vm_test.sh [VM_C]     default: dxrun/vm.c next to this script
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/dxrun/vm.c}
src=$(cd "$(dirname "$src")" && pwd)/$(basename "$src")
tmp=$(mktemp -d "${TMPDIR:-/tmp}/dxrun-vm.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "dxrun_vm_test: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
"$cc" -std=gnu11 -O2 -g -Wall -Wno-unused-function -I"$here/dxrun" "-DVM_C=\"$src\"" -o "$tmp/t" "$here/dxrun_vm_test.c"
"$tmp/t"
