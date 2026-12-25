#!/bin/bash
# 10.INIX-753: Mac oracle for the keychain and session checks of a consumer's macOS job (tools/ci/macos-runtime-tests.sh there): the
# `security` keychain lifecycle it runs (create, settings, unlock, default, search list, lock, delete), `launchctl managername`, the bare
# login keychain's state, and scripts/darwinuser/fixtures/kc753.c (the legacy keychain API calls of apple-native-keyring-store and
# CGSessionCopyCurrentDictionary). Observed behaviour only; Apple's own command-line tools are run. The runner's default keychain and
# search list are put back at the end.
# Workflow xctest-oracle.yml, script scripts/darwinuser/oracle753.sh. Output between "=== INIX-753" markers.
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d /tmp/inix-753.XXXXXX)
sec() { echo "=== INIX-753 $1"; }
q() { local rc=0; "$@" 2>&1 || rc=$?; echo "[exit $rc] $*"; }
strip() { sed 's/^[[:space:]]*"//; s/"$//'; }
sec HOST; sw_vers; uname -m; id -un; echo "HOME=$HOME"
sec SYSCTL
q sysctl security.mac.sandbox.sentinel
q sysctl kern.bootsessionuuid
sec LAUNCHCTL
q launchctl managername
q launchctl managerpid
q launchctl manageruid
q launchctl print "gui/$(id -u)" 2>&1 | head -5
sec BARE
q security default-keychain -d user
q security list-keychains -d user
q security list-keychains -d system
q security default-keychain -d system
q security login-keychain -d user
ls -la "$HOME/Library/Keychains" 2>&1 | sed 's/[0-9A-F]\{8\}-[0-9A-F-]\{27\}/<UUID>/'
q security show-keychain-info "$HOME/Library/Keychains/login.keychain-db"
q security find-generic-password -s inix753-absent
sec PROBE
xcrun clang -O1 -Wno-deprecated-declarations -framework Security -framework CoreFoundation -framework CoreGraphics -o "$W/kc753" scripts/darwinuser/fixtures/kc753.c
q "$W/kc753" session
q "$W/kc753" default
q "$W/kc753" default-ui
q "$W/kc753" life "$W/probe.keychain-db"
q "$W/kc753" locked-ui "$W/ui.keychain-db"
sec CLI
prev=$(security default-keychain -d user 2>/dev/null | strip)
prevlist=(); while IFS= read -r l; do [ -n "$l" ] && prevlist+=("$l"); done < <(security list-keychains -d user 2>/dev/null | strip)
kc="$W/ci.keychain-db"
q security create-keychain -p ci-throwaway-pw "$kc"
q security show-keychain-info "$kc"
q security set-keychain-settings -t 3600 "$kc"
q security show-keychain-info "$kc"
q security unlock-keychain -p ci-throwaway-pw "$kc"
q security unlock-keychain -p wrong "$kc"
q security default-keychain -d user -s "$kc"
q security default-keychain -d user
q security list-keychains -d user
q security list-keychains -d user -s "$kc" "${prevlist[@]}"
q security list-keychains -d user
q security add-generic-password -s inix753 -a probe -w secret "$kc"
q security add-generic-password -s inix753 -a probe -w secret "$kc"
q security find-generic-password -s inix753 -a probe -w "$kc"
q security find-generic-password -s inix753 -a probe -w
q security find-generic-password -s inix753 -a probe "$kc"
q security add-generic-password -U -s inix753 -a probe -w replaced "$kc"
q security find-generic-password -s inix753 -a probe -w "$kc"
q security lock-keychain "$kc"
q security show-keychain-info "$kc"
q "$W/kc753" default
q security find-generic-password -s inix753 -a probe -w "$kc"
q security unlock-keychain -p ci-throwaway-pw "$kc"
q security delete-generic-password -s inix753 -a probe "$kc"
q security delete-generic-password -s inix753 -a probe "$kc"
q security show-keychain-info "$kc"
q security default-keychain -d user -s "${prev:-$HOME/Library/Keychains/login.keychain-db}"
q security list-keychains -d user -s "${prevlist[@]:-$HOME/Library/Keychains/login.keychain-db}"
q security delete-keychain "$kc"
q security delete-keychain "$kc"
ls "$kc" 2>&1
q security default-keychain -d user
q security list-keychains -d user
sec SESSION
q sw_vers -productVersion
q system_profiler SPSoftwareDataType
sec END
rm -rf "$W"
