#!/bin/sh
# 10.INIX-781: XcodeGen for `tauri ios init` / `tauri ios build` (cargo-mobile2 runs `xcodegen generate`) on Linux. XcodeGen is plain Swift and
# builds on Linux with the setup action's Swift toolchain: the release tarball (sha256 pinned), its own Package.resolved (exact revisions).
# The Mac oracle (mac_oracle_ios.sh) builds the same version from the same source.
#   xcodegen.sh OUT      builds once into OUT/xcodegen-<version>-r3/ and prints the folder that holds `xcodegen`
#   xcodegen.sh --dir    prints that folder's name (scripts/ci/xcodegen-inputs.sh pulls the CI build there, so a consumer job does not build it)
# XCODEGEN_RPATH=1 (scripts/ci/xcodegen-inputs.sh) links with RUNPATH $ORIGIN/lib, so the binary loads the Swift runtime libraries that
# xcodegen-inputs.sh copies into libexec/lib, not those of the toolchain that built it, and the CI build runs on any runner. (A static Swift
# standard library does not serve: its Foundation writes no property list, "property lists cannot contain objects of type 'Not A Type'".)
set -eu
V=2.46.0
SHA=c83c7bd70255b0ddf4116dadce16bdf0e5939165b43a544e124de294ec84aa27
DIR=xcodegen-$V-r3
[ "${1:-}" = --dir ] && { echo "$DIR"; exit 0; }
OUT=$1/$DIR
if [ ! -x "$OUT/bin/xcodegen" ]; then
  W=$1/xcodegen-$V.work; rm -rf "$W" "$OUT"; mkdir -p "$W" "$OUT/bin" "$OUT/libexec"
  curl -fsSL --retry 3 -o "$W/src.tgz" "https://github.com/yonaskolb/XcodeGen/archive/refs/tags/$V.tar.gz"
  echo "$SHA  $W/src.tgz" | sha256sum -c - >&2
  tar -xzf "$W/src.tgz" -C "$W"
  # -no-toolchain-stdlib-rpath: no RUNPATH into the build's toolchain, so only $ORIGIN/lib serves (xcodegen-inputs.sh checks it with ldd)
  SF=; [ "${XCODEGEN_RPATH:-}" = 1 ] && SF='-Xswiftc -no-toolchain-stdlib-rpath -Xlinker -rpath -Xlinker $ORIGIN/lib'
  # GIT_CONFIG_GLOBAL: SwiftPM clones the dependencies with git; a user git config with hooks (git-lfs) must not run in them
  (cd "$W/XcodeGen-$V" && GIT_CONFIG_GLOBAL=/dev/null swift build -c release $SF --product xcodegen >&2 &&
   bin=$(swift build -c release $SF --show-bin-path) && cp "$bin/xcodegen" "$OUT/libexec/" &&
   for b in "$bin"/*.resources "$bin"/*.bundle; do [ -e "$b" ] && cp -R "$b" "$OUT/libexec/"; done; true)
  [ -x "$OUT/libexec/xcodegen" ] || { echo "xcodegen.sh: the XcodeGen build failed" >&2; rm -rf "$OUT"; exit 1; }
  cat > "$OUT/bin/xcodegen" <<'W'
#!/bin/sh
[ -n "${USER:-}" ] || USER=$(id -un 2>/dev/null) || USER=inix; [ -n "$USER" ] || USER=inix; export USER
exec "$(dirname "$(dirname "$(realpath "$0")")")/libexec/xcodegen" "$@"
W
  chmod +x "$OUT/bin/xcodegen"
  [ "${XCODEGEN_RPATH:-}" = 1 ] || "$OUT/bin/xcodegen" --version >&2   # with XCODEGEN_RPATH, after xcodegen-inputs.sh has put the libraries in place
  rm -rf "$W"
fi
echo "$OUT/bin"
