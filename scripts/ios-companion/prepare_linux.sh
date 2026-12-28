#!/usr/bin/env bash
# Use the same download pins as iNIX. Never execute or source the CI provider script.
set -euo pipefail

stage=$1
work=$2
mkdir -p "$work"
work=$(realpath "$work")
scratch=$(mktemp -d "$work/fetch.XXXXXXXX")
trap 'python3 -I -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$scratch"' EXIT

fetch() {
    local name=$1 path=$2 url digest
    url=$(sed -n "s/^$1_URL=//p" scripts/ci/xcode-inputs.sh)
    digest=$(sed -n "s/^$1_SHA=//p" scripts/ci/xcode-inputs.sh)
    [[ "$url" == https://* && "$digest" =~ ^[a-f0-9]{64}$ ]] || {
        echo "Missing $name pin in xcode-inputs.sh" >&2
        exit 1
    }
    curl --fail --silent --show-error --proto '=https' --proto-redir '=https' --location \
        --retry 3 --output "$path" "$url"
    printf '%s  %s\n' "$digest" "$path" | sha256sum --check
}

case "$stage" in
    sdk)
        fetch PIP "$scratch/pip.pyz"
        python3 -I "$scratch/pip.pyz" install --disable-pip-version-check --no-cache-dir \
            --target "$scratch/pydeps" --require-hashes -r scripts/ci/pip-fsapfs.txt
        fetch LZFSE "$scratch/lzfse.tar.gz"
        tar -xzf "$scratch/lzfse.tar.gz" -C "$scratch"
        sources=()
        for src in "$scratch"/lzfse-*/src/*.c; do
            [[ $src == */lzfse_main.c ]] || sources+=("$src")
        done
        gcc -O2 -shared -fPIC -o "$scratch/liblzfse.so" "${sources[@]}"
        # APFS revisits metadata in many layers. Use the iNIX input cache only
        # during extraction. Do not include disk images in the Actions cache.
        INIX_LAYER_CACHE="$scratch/layers" INIX_PYDEPS="$scratch/pydeps" INIX_LIBLZFSE="$scratch/liblzfse.so" \
            python3 -I scripts/ios-companion/iphoneos_sdk.py "$work"
        ;;
    tools)
        # Swift's bundled lld cannot link for iOS. Extract only the pinned upstream linker.
        fetch LLVM "$scratch/llvm.tar.xz"
        mkdir -p "$work/bin" "$work/swift"
        tar -xJf "$scratch/llvm.tar.xz" -C "$work" --strip-components=1 --wildcards '*/bin/lld' '*/bin/ld64.lld'
        rm "$scratch/llvm.tar.xz"
        fetch SWIFT "$scratch/swift.tar.gz"
        tar -xzf "$scratch/swift.tar.gz" -C "$work/swift" --strip-components=1 --exclude='*/usr/lib/swift_static'
        fetch OAM "$work/bin/OpenAppleMacrosServer"
        chmod +x "$work/bin/OpenAppleMacrosServer"
        ;;
    *)
        echo "Usage: $0 {sdk|tools} DESTINATION" >&2
        exit 2
        ;;
esac
