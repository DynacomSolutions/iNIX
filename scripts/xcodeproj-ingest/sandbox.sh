#!/bin/bash
# 3.INIX-537: run one command on untrusted project sources in an unprivileged sandbox with no network.
#   sandbox.sh RW_DIR [RO_DIR ...] -- COMMAND ...
# bubblewrap: new user, network, PID, IPC and UTS namespaces (no root, CapEff 0, only a down-less `lo`), the host's /usr and /etc read only,
# each RO_DIR read only, RW_DIR the only writable directory, /tmp and $HOME empty tmpfs (no ~/.secrets, no ~/.ssh), no docker socket.
# Manifest evaluation, Run Script phases and the compilers all run in here; the host only parses (python3 -I) and clones.
# 4.INIX-554: `--overlay DIR` among the RO_DIRs gives DIR a throwaway writable layer (bwrap --tmp-overlay on a tmpfs): the build may write into
# the sources, as an Xcode Run Script does (stats sets a version in a source Info.plist), and the host copy stays unchanged. Overlays are
# mounted after the read-only binds, so they win over an RO_DIR that holds them. /usr/libexec/PlistBuddy is the Linux stand-in
# (scripts/swiftbuild/standins/plistbuddy.py), bound into a read-only overlay of the host's /usr/libexec.
# 4.INIX-574: `--overlay-into UPPER WORK DIR` gives DIR a writable layer whose writes land in UPPER on the host (bwrap --overlay; WORK is
# overlayfs' scratch); DIR itself stays unchanged. corpus_build.py runs a pin's documented generator this way and copies only the declared
# outputs out of UPPER.
set -eu
H=$(cd "$(dirname "$0")" && pwd)
rw=$1; shift; ro=(); ov=()
while [ "$1" != "--" ]; do
  if [ "$1" = --overlay ]; then ov+=(--overlay-src "$2" --tmp-overlay "$2"); shift 2
  elif [ "$1" = --overlay-into ]; then mkdir -p "$2" "$3"; ov+=(--overlay-src "$4" --overlay "$2" "$3" "$4"); shift 4
  else ro+=(--ro-bind "$1" "$1"); shift; fi
done; shift
mkdir -p "$rw"
# 9.INIX-585: a CI pod has no user namespaces (docs/research/inix-525-metal-xcode27-container.md), so bubblewrap cannot start. Only ci553.sh sets this value, after a failed probe,
# and only to build the repository's own WatchKit fixture, which is not untrusted; the pod is then the boundary. HOME and TMPDIR stay empty and writable, as they are in the sandbox.
# 10.INIX-742: inix-xcodebuild (the consumer entry) sets `consumer` when bubblewrap cannot start: a repository's own CI builds its own project in its own
# pod, as `swift build` would, so the pod is the boundary there too.
if [ "${INIX_SANDBOX_NONE:-}" = own-fixture ] || [ "${INIX_SANDBOX_NONE:-}" = consumer ]; then
  # 10.INIX-781: INIX_SCRIPT_ENV=caller keeps the caller's HOME and TMPDIR too (rustup and cargo live under HOME), as xcodebuild does.
  [ "${INIX_SANDBOX_NONE:-}" = consumer ] && [ "${INIX_SCRIPT_ENV:-}" = caller ] && { mkdir -p "$rw"; cd "$rw"; exec "$@"; }
  mkdir -p "$rw/.home" "$rw/.tmp"; cd "$rw"; exec env HOME="$rw/.home" TMPDIR="$rw/.tmp" "$@"
fi
exec bwrap --unshare-all --die-with-parent --new-session \
  --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/bin /bin --symlink usr/bin /sbin --ro-bind /etc /etc \
  --overlay-src /usr/libexec --tmp-overlay /usr/libexec --ro-bind "$H/../swiftbuild/standins/plistbuddy.py" /usr/libexec/PlistBuddy --remount-ro /usr/libexec \
  --proc /proc --dev /dev --tmpfs /tmp --tmpfs "$HOME" "${ro[@]}" "${ov[@]}" --bind "$rw" "$rw" --setenv HOME "$HOME" --setenv TMPDIR /tmp --chdir "$rw" "$@"
