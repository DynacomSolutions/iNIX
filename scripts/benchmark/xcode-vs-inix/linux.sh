#!/usr/bin/env bash
# Fetch only publicly distributable host tools. No Apple SDK, registry or root.
set -euo pipefail
bench=$(cd "$(dirname "$0")" && pwd)
. "$bench/../../ci/linux-host.sh"
tools=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/inix-tools.XXXXXXXX")

fetch_checked() {
  curl --proto '=https' --fail --location --silent --show-error --retry 3 --output "$3" "$1"
  echo "$2  $3" | sha256sum --check - >&2
}

# Swift bundles clang, lld (including its Mach-O driver) and the Embedded
# Swift module. Use the identical release and deployment target on both CPUs.
fetch_checked "$SWIFT_URL" "$SWIFT_SHA" "$tools/swift.tar.gz"
tar -xzf "$tools/swift.tar.gz" -C "$tools"
export PATH="$tools/$swift_tree/usr/bin:$PATH"
if [[ "$linux_arch" == x86_64 ]]; then
  # This is Debian's static qemu-user. Extract just this Linux-user emulator.
  fetch_checked 'https://deb.debian.org/debian/pool/main/q/qemu/qemu-user_10.0.13+ds-0+deb13u1_amd64.deb' \
    ca6ede739327a20ae5a3498230c8a3a9a072c586e131bc6bcc1201eb1725e336 "$tools/qemu.deb"
  ar p "$tools/qemu.deb" data.tar.xz | tar -xJf - -C "$tools" ./usr/bin/qemu-aarch64
  export QEMU="$tools/usr/bin/qemu-aarch64"
  xml_sha=e0c6b63ce4602a036a526f60fe5e6c1586710688058d98fc1001b9b3147b7efd
else
  xml_sha=a66b9c960acef8ed9653223cbd00b155a92ebb758ea13a788c41609246c23bc7
fi
# Newer runners may only have libxml2.so.16. Keep the Swift host libraries
# private to this job, including on images without libncurses.so.6.
fetch_checked "https://deb.debian.org/debian/pool/main/libx/libxml2/libxml2_2.12.7+dfsg+really2.9.14-2.1+deb13u3_$deb_arch.deb" \
  "$xml_sha" "$tools/xml.deb"
fetch_checked "$NCURSES_URL" "$NCURSES_SHA" "$tools/ncurses.deb"
fetch_checked "$TINFO_URL" "$TINFO_SHA" "$tools/tinfo.deb"
for archive in xml ncurses tinfo; do
  ar p "$tools/$archive.deb" data.tar.xz | tar -xJf - -C "$tools"
done
export LD_LIBRARY_PATH="$tools/usr/lib/$linux_arch-linux-gnu:$tools/lib/$linux_arch-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec python3 -I "$bench/benchmark.py" "$@"
