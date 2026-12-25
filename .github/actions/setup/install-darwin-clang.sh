#!/bin/sh
# Install native LLVM drivers into a job-local Xcode toolchain on Linux.
set -eu
if [ "$#" -ne 2 ]; then
    echo "Usage: install-darwin-clang.sh CLANG TOOLCHAIN_BIN" >&2
    exit 2
fi

here=$(cd "$(dirname "$0")" && pwd)
clang=$1
bin=$2
test -x "$clang"
mkdir -p "$bin"

# Copy the binary so Clang finds the resource directory and libc++ in this overlay.
cp -L --reflink=auto --remove-destination "$clang" "$bin/clang"
ln -f "$bin/clang" "$bin/clang++"

# Clang loads these defaults before arguments from the command line or response files.
install -m 644 "$here/darwin-clang.cfg" "$bin/clang.cfg"
ln -f "$bin/clang.cfg" "$bin/clang++.cfg"
