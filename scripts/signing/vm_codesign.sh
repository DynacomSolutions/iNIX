#!/bin/bash
# 8.INIX-253: run Apple's own codesign on the bundles scripts/signing/suite.py signs on Linux (`suite.py run --export DIR`), and on Apple-signed controls.
# Usage: vm_codesign.sh DIR   (DIR holds <target>-adhoc|identity|adhoc-restricted|unsigned.tgz, a matching .items file each, and root.pem). Prints one "== name ==" block per step; never exits early.
# Nothing here contacts an Apple service: codesign signs ad hoc (`-s -`) and verifies locally.
MODE=${2:-all}  # "restricted" (3.INIX-298): only the adhoc-restricted bundles, with -vvv output
D=$(cd "$1" && pwd); W=$(mktemp -d); cd "$W" || exit 1
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1; echo "exit: $?"; }
ents() { codesign -d --entitlements :- "$1" 2>&1; }
croot() { if [ -f "$1/Contents/_CodeSignature/CodeResources" ]; then plutil -p "$1/Contents/_CodeSignature/CodeResources"; else plutil -p "$1/_CodeSignature/CodeResources"; fi; }
unpack() { mkdir "$1" && tar -xzf "$D/$1.tgz" -C "$1"; }

step host sh -c 'sw_vers; uname -m; xcodebuild -version'

if [ "$MODE" = restricted ]; then
  for T in "$D"/*-adhoc-restricted.tgz; do
    N=$(basename "$T" .tgz); unpack "$N"; A=$(ls -d "$N"/*.app | head -1)
    printf '\n##### BUNDLE %s\n' "$N"
    step "$N verify deep strict" codesign --verify --deep --strict -vvv "$A"
    while IFS=$'\t' read -r KIND REL; do
      P="$A"; [ -n "$REL" ] && P="$A/$REL"
      step "$N item [$REL] $KIND verify" codesign --verify --strict -vvv "$P"
      step "$N item [$REL] $KIND display" codesign -d -vvv "$P"
    done < "$D/$N.items"
  done
  exit 0
fi

# 1. Bundles signed by rcodesign on Linux: the whole tree, then every item on its own.
for T in "$D"/*-adhoc.tgz "$D"/*-identity.tgz; do
  N=$(basename "$T" .tgz); unpack "$N"; A=$(ls -d "$N"/*.app | head -1)
  printf '\n##### BUNDLE %s\n' "$N"
  step "$N verify deep strict" codesign --verify --deep --strict --verbose=4 "$A"
  step "$N root CodeResources" croot "$A"
  while IFS=$'\t' read -r KIND REL; do
    P="$A"; [ -n "$REL" ] && P="$A/$REL"
    step "$N item [$REL] $KIND verify" codesign --verify --strict --verbose=4 "$P"
    step "$N item [$REL] $KIND display" codesign -dvv "$P"
    step "$N item [$REL] $KIND entitlements" ents "$P"
  done < "$D/$N.items"
done

# 2. Apple signs the unsigned labs itself, ad hoc, nested first, and we print what it seals.
for T in "$D"/*-unsigned.tgz; do
  N=$(basename "$T" .tgz); TGT=${N%-unsigned}; unpack "$N"; A=$(ls -d "$N"/*.app | head -1); OPT=""; [ "$TGT" = macos ] && OPT="--options runtime"
  printf '\n##### APPLE-SIGNED CONTROL %s\n' "$N"
  while IFS=$'\t' read -r KIND REL; do
    P="$A"; [ -n "$REL" ] && P="$A/$REL"
    step "$N apple sign [$REL] $KIND" codesign --force -s - $OPT "$P"
  done < "$D/$N.items"
  step "$N apple verify deep strict" codesign --verify --deep --strict --verbose=4 "$A"
  step "$N apple root CodeResources" croot "$A"
done
