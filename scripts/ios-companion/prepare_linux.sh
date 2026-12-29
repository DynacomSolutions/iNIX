#!/usr/bin/env bash
# Use the same download pins as iNIX. Never execute or source xcode-inputs.sh.
set -euo pipefail

resolve_pin() {
    local name=$1 source_file url digest
    case "$name" in
        PIP|LZFSE)
            source_file="scripts/ci/xcode-inputs.sh"
            url=$(sed -n "s/^${name}_URL=//p" "$source_file")
            digest=$(sed -n "s/^${name}_SHA=//p" "$source_file")
            ;;
        LLVM|SWIFT|OAM)
            source_file="scripts/ci/linux-host.sh"
            {
                read -r url
                read -r digest
            } < <(
                # shellcheck source=scripts/ci/linux-host.sh
                set -eu
                . "$source_file" >/dev/null
                url_var="${name}_URL"
                sha_var="${name}_SHA"
                printf '%s\n%s\n' "${!url_var:-}" "${!sha_var:-}"
            )
            ;;
        *)
            echo "Unknown pin name: $name" >&2
            exit 2
            ;;
    esac
    [[ "$url" == https://* && "$digest" =~ ^[a-f0-9]{64}$ ]] || {
        echo "Missing or invalid $name pin in $source_file" >&2
        exit 1
    }
    PIN_URL=$url
    PIN_SHA=$digest
}

fetch() {
    local name=$1 path=$2
    resolve_pin "$name"
    curl --fail --silent --show-error --proto '=https' --proto-redir '=https' --location \
        --retry 3 --output "$path" "$PIN_URL"
    printf '%s  %s\n' "$PIN_SHA" "$path" | sha256sum --check
}

stage=${1:-}
if [[ "$stage" == "--check-pins" ]]; then
    for pin in PIP LZFSE LLVM SWIFT OAM; do
        resolve_pin "$pin"
        echo "ok  $pin  $PIN_SHA  $PIN_URL"
    done
    exit 0
fi

work=${2:-}
if [[ -z "$stage" || -z "$work" ]]; then
    echo "Usage: $0 {sdk|tools} DESTINATION | --check-pins" >&2
    exit 2
fi
mkdir -p "$work"
work=$(realpath "$work")
scratch=$(mktemp -d "$work/fetch.XXXXXXXX")
trap 'python3 -I -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$scratch"' EXIT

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
        echo "Usage: $0 {sdk|tools} DESTINATION | --check-pins" >&2
        exit 2
        ;;
esac
