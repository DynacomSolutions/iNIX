#!/bin/bash
# fetch.sh DIR : clones the pinned sources of PINS into DIR (nvtt, ispctc, astc, etc2comp) and unpacks the pinned ISPC release into DIR/ispc. Needs network; checks the sha256 of the ISPC tarball.
set -e
DIR=$1; PINS="$(dirname "$0")/PINS"; mkdir -p "$DIR"
pin() { grep "^$1=" "$PINS"; }
for n in nvtt ispctc astc etc2comp; do
  line=$(pin $n); url=$(echo "$line" | sed 's/^[^=]*=//; s/ .*//'); sha=$(echo "$line" | sed 's/^[^=]*=[^ ]* //; s/ .*//')
  git clone -q "$url" "$DIR/$n"; git -C "$DIR/$n" checkout -q "$sha"
done
line=$(pin ispc); url=$(echo "$line" | sed 's/^[^=]*=//; s/ .*//'); sum=$(echo "$line" | sed 's/.*sha256=//; s/ .*//')
curl -sL -o "$DIR/ispc.tgz" "$url"; echo "$sum  $DIR/ispc.tgz" | sha256sum -c - >/dev/null || { echo "ispc tarball sha256 mismatch" >&2; exit 1; }
mkdir -p "$DIR/ispc"; tar xzf "$DIR/ispc.tgz" -C "$DIR/ispc" --strip-components=1
