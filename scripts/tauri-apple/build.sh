#!/bin/sh
# 10.INIX-745: build tauri-cli VERSION from crates.io with the macOS bundler enabled on Linux (patch.py), as $OUT/cargo-tauri.
#   build.sh VERSION OUT       e.g. build.sh 2.12.4 "$INIX_HOME/tauri/2.12.4"
# The tauri-cli crate is checked against the crates.io index checksum, tauri-bundler against the checksum in tauri-cli's own Cargo.lock, and
# the build is `cargo build --locked` with that lock file, only tauri-bundler's entry pointing at the patched copy. A finished build is kept:
# $OUT/stamp names the version and patch.py's hash, and a second call with the same pair does nothing.
set -eu
V=${1:?usage: build.sh VERSION OUT}; OUT=${2:?usage: build.sh VERSION OUT}
here=$(cd "$(dirname "$0")" && pwd)
stamp="tauri-cli $V patch $(sha256sum "$here/patch.py" | cut -c1-16)"
if [ -x "$OUT/cargo-tauri" ] && [ "$(cat "$OUT/stamp" 2>/dev/null)" = "$stamp" ]; then echo "tauri-apple: $stamp already built in $OUT" >&2; exit 0; fi
command -v cargo >/dev/null || { echo "tauri-apple: cargo not on PATH (install Rust first, e.g. dtolnay/rust-toolchain)" >&2; exit 2; }
W=$OUT/src; rm -rf "$W"; mkdir -p "$W"
fetch() {   # fetch NAME VERSION SHA256: the .crate from crates.io, checked, unpacked in $W
  curl -fsSL --retry 3 -o "$W/$1-$2.crate" "https://static.crates.io/crates/$1/$2/download"
  echo "$3  $W/$1-$2.crate" | sha256sum -c --quiet - || { echo "tauri-apple: $1 $2 checksum mismatch" >&2; exit 1; }
  tar -xzf "$W/$1-$2.crate" -C "$W"
}
case $V in */*|*..*|'') echo "tauri-apple: bad version '$V'" >&2; exit 2 ;; esac
sum=$(curl -fsSL --retry 3 https://index.crates.io/ta/ur/tauri-cli | python3 -Ic 'import json,sys
v=sys.argv[1]
for l in sys.stdin:
    e=json.loads(l)
    if e["vers"]==v and not e.get("yanked"): print(e["cksum"])' "$V")
[ -n "$sum" ] || { echo "tauri-apple: tauri-cli $V is not on crates.io (or yanked)" >&2; exit 1; }
fetch tauri-cli "$V" "$sum"
C=$W/tauri-cli-$V
set -- $(python3 -Ic 'import sys,tomllib
for p in tomllib.load(open(sys.argv[1],"rb"))["package"]:
    if p["name"]=="tauri-bundler": print(p["version"], p["checksum"])' "$C/Cargo.lock")
BV=$1; fetch tauri-bundler "$BV" "$2"
# 10.INIX-781: cargo-mobile2 (the `tauri ios` machinery) too
set -- $(python3 -Ic 'import sys,tomllib
for p in tomllib.load(open(sys.argv[1],"rb"))["package"]:
    if p["name"]=="cargo-mobile2": print(p["version"], p["checksum"])' "$C/Cargo.lock")
MV=$1; fetch cargo-mobile2 "$MV" "$2"
python3 -I "$here/patch.py" --cli "$C" --bundler "$W/tauri-bundler-$BV" --mobile2 "$W/cargo-mobile2-$MV" >&2
# the lock file stays as published except that tauri-bundler and cargo-mobile2 are now path dependencies (no source, no checksum)
printf '\n[patch.crates-io]\ntauri-bundler = { path = "../tauri-bundler-%s" }\ncargo-mobile2 = { path = "../cargo-mobile2-%s" }\n' "$BV" "$MV" >> "$C/Cargo.toml"
python3 -Ic 'import re,sys
p=sys.argv[1]; s=open(p).read()
for name in ("tauri-bundler", "cargo-mobile2"):
    s,n=re.subn(r"(name = \"%s\"\nversion = \"[^\"]+\"\n)source = \"[^\"]+\"\nchecksum = \"[^\"]+\"\n" % name, r"\1", s)
    assert n==1, name + " lock entry not found"
open(p,"w").write(s)' "$C/Cargo.lock"
# no shared target dir: CARGO_TARGET_DIR of the consumer would mix this build with theirs
# TAURI_APPLE_TARGET_DIR (development): keep the Cargo target folder between builds
T=${TAURI_APPLE_TARGET_DIR:-$W/target}
(cd "$C" && CARGO_TARGET_DIR="$T" cargo build --release --locked --bin cargo-tauri >&2)
cp "$T/release/cargo-tauri" "$OUT/cargo-tauri.new"; mv "$OUT/cargo-tauri.new" "$OUT/cargo-tauri"
echo "$stamp" > "$OUT/stamp"; rm -rf "$W"
echo "tauri-apple: built $stamp (tauri-bundler $BV) in $OUT" >&2
