#!/bin/sh
# Check the Mach-O symbol emitted by the native drivers in an Xcode overlay.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=$1
bin=$work/bin
sh "$here/../../.github/actions/setup/install-darwin-clang.sh" "$INIX_CLANG" "$bin"

cat > "$work/concept.cpp" <<'CPP'
template <typename T>
concept Concept = sizeof(T) > 0;

template <Concept T>
void f() {}

template void f<int>();
CPP
printf '%s\n' -fclang-abi-compat=latest > "$work/override.rsp"

check_symbol() {
    expected=$1
    shift
    "$@" --target=arm64-apple-macos15 -std=c++20 -c "$work/concept.cpp" -o "$work/concept.o"
    actual=$("$INIX_LLVM_BIN/llvm-nm" --defined-only --extern-only --just-symbol-name "$work/concept.o")
    if [ "$actual" != "$expected" ]; then
        printf 'Expected %s, got %s\n' "$expected" "$actual" >&2
        exit 1
    fi
}

for driver in clang clang++; do
    check_symbol __Z1fIiEvv "$bin/$driver"
    check_symbol __Z1fITk7ConceptiEvv "$bin/$driver" -fclang-abi-compat=latest
    check_symbol __Z1fITk7ConceptiEvv "$bin/$driver" "@$work/override.rsp"
done
echo "Darwin Clang constrained template ABI matches Apple Clang"
