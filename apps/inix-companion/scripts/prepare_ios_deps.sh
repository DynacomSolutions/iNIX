#!/usr/bin/env bash
# Build static libraries only. The unsigned apps contain no embedded frameworks.
set -euo pipefail
work=${1:?supply a build directory}
mkdir -p "$work"
cd "$work"
work=$PWD

fetch() {
    local file=$1 url=$2 expected=$3
    if [[ ! -f $file ]]; then
        curl --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
            --retry 3 --output "$file.part" "$url"
        mv "$file.part" "$file"
    fi
    python3 -I - "$file" "$expected" <<'PY'
import hashlib
import pathlib
import sys
if hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit(f"SHA256 mismatch for {sys.argv[1]}")
PY
}

fetch rc.zip \
    https://github.com/xtool-org/swift-rcodesign/releases/download/source-0.2.0/RCodesignBinary.artifactbundle.zip \
    78735ce9e52740a67f1fffc8aa48c97578824fb87cc4a76ca1fc59d9197197e2
unzip -oq rc.zip 'RCodesignBinary.artifactbundle/include/*' 'RCodesignBinary.artifactbundle/arm64-apple-ios/*'

fetch ossl.tar.gz \
    https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz \
    809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
tar -xzf ossl.tar.gz
mkdir -p openssl-ios
cd openssl-ios
if [[ $(uname -s) == Darwin ]]; then
    export CC="$(xcrun --sdk iphoneos --find clang)"
    export AR="$(xcrun --sdk iphoneos --find ar)"
    export RANLIB="$(xcrun --sdk iphoneos --find ranlib)"
    sdk="$(xcrun --sdk iphoneos --show-sdk-path)"
    jobs=$(sysctl -n hw.logicalcpu)
else
    export CC="$INIX_SWIFT_BIN/clang"
    export AR="$INIX_SWIFT_BIN/llvm-ar"
    export RANLIB="$INIX_SWIFT_BIN/llvm-ranlib"
    sdk=$INIX_SDK_IPHONEOS
    jobs=$(nproc)
fi
export CFLAGS="-target arm64-apple-ios17.0 -isysroot $sdk -Os"
# Use the same iPhoneOS target for Configure, compiler invocations and the Swift link.
perl "$work/openssl-3.5.10/Configure" ios64-xcrun no-shared no-module no-tests no-apps \
    no-engine no-dso no-legacy no-autoload-config --prefix="$work/openssl-prefix"
make -s -j"$jobs" build_libs
