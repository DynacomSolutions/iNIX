#!/bin/bash
# 10.INIX-929 Mac oracle: what does `spctl --assess` say about the ad hoc Tauri probe, installed from app.tar.gz and from a dmg?
# Builds examples/tauri-apple-probe as mac_oracle.sh does (ad hoc signed, APPLE_SIGNING_IDENTITY=-), then, on the ephemeral VM:
#   1. app.tar.gz of the .app, unpacked with tar (nothing registered), spctl --type execute -vv on the app;
#   2. the same unpacked again with a browser's quarantine flag on the app, spctl again;
#   3. a dmg of the app (hdiutil create), quarantined, attached read-only, spctl on the mounted app, then spctl --type open on the dmg.
# The network is cut first (CloudKit's name to 0.0.0.0 and Apple's 17.0.0.0/8 blocked by pf), as in oracle733.sh, because the dxrun lane
# has no network path (scripts/tauri-apple/spctl929.py compares the two). The output is spctl929.py's transcript format, between markers.
# The committed reference came from Actions run 46055227473 on macOS 26.5.
# To extract the reference from downloaded runner output, use:
# python3 -I scripts/tauri-apple/spctl929.py extract LOG examples/tauri-apple-probe/mac-spctl.txt
# Changes the job VM only (hosts line, pf rule, a mount, its work folder); a trap undoes each of them on every exit path (the pf rules by reloading /etc/pf.conf), also on a build failure or a signal.
# Exit 0 with the record; exit 1 (and no markers) when the build failed, so that a failed run never gives a record. Every spctl and hdiutil call is bounded (perl alarm, 180 s).
set +e
repo=$(cd "$(dirname "$0")/../.." && pwd)
TAURI_CLI=${TAURI_CLI:-2.12.4}
work=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/tauri-apple-spctl; rm -rf "$work"; mkdir -p "$work"
W=$work/w; mkdir -p "$W"
HOSTS_LINE="0.0.0.0 api.apple-cloudkit.com"; PF_WAS=$(sudo pfctl -s info 2>/dev/null | sed -n 's/^Status: \([A-Za-z]*\).*/\1/p'); NET_CUT=
undo() {  # every change to the VM, undone (also when half done): the mount, the hosts line, the pf rule, the work folder
  hdiutil detach -quiet -force "$W/mnt" >/dev/null 2>&1
  if [ -n "$NET_CUT" ]; then
    sudo sed -i '' "/^$HOSTS_LINE\$/d" /etc/hosts; sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder
    # restore the original ruleset (the VM's /etc/pf.conf, as it was loaded before), then the original state: flushing the rules would drop the system's own
    sudo pfctl -q -f /etc/pf.conf >/dev/null 2>&1; [ "$PF_WAS" = Enabled ] || sudo pfctl -q -d >/dev/null 2>&1
  fi
  rm -rf "$work"
}
trap undo EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
bound() { perl -e 'alarm shift; exec @ARGV or exit 127' 180 "$@"; }  # SIGALRM ends this one command (exit 142), no other process
export RUSTUP_HOME=$work/rustup CARGO_HOME=$work/cargo CARGO_TARGET_DIR=$work/target PATH=$work/cargo/bin:$PATH
if ! command -v cargo >/dev/null || ! cargo --version | grep -q '^cargo 1\.99\.0'; then
  curl -fsSL -o "$work/rustup-init" https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-apple-darwin/rustup-init
  echo "63752a1919a3a4793173ec70f8f212621a7ce38ba6a246095984482f4de20f9f  $work/rustup-init" | shasum -a 256 -c -
  chmod +x "$work/rustup-init"
  "$work/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.0 --target aarch64-apple-darwin
fi
cargo install --locked --version "=$TAURI_CLI" tauri-cli >/dev/null 2>&1 || cargo install --locked --version "=$TAURI_CLI" tauri-cli
(cd "$repo/examples/tauri-apple-probe/src-tauri" && APPLE_SIGNING_IDENTITY=- cargo tauri build --ci --target aarch64-apple-darwin --bundles app) >"$work/build.log" 2>&1 || { tail -n 30 "$work/build.log"; echo "build failed"; }
APP=$CARGO_TARGET_DIR/aarch64-apple-darwin/release/bundle/macos/TauriAppleProbe.app
[ -d "$APP" ] || { echo "no $APP: no record"; exit 1; }
step() { printf '\n== %s ==\n' "$1"; shift; bound "$@" 2>&1 | sed -e "s#/private$W#\$W#g" -e "s#$W#\$W#g"; echo "exit: ${PIPESTATUS[0]}"; }
Q="0083;$(printf '%x' "$(date +%s)");Safari;"
echo "=====INIX-929-RESULTS-BEGIN====="
step host sh -c "sw_vers; uname -m; spctl --status; codesign -dv '$APP' 2>&1 | grep -E '^(Identifier|Signature|CodeDirectory)'"
NET_CUT=1; echo "$HOSTS_LINE" | sudo tee -a /etc/hosts >/dev/null; sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder
printf "block drop out quick inet from any to 17.0.0.0/8\nblock drop out quick inet6 from any to 2403:300::/32\n" > "$work/pf929.conf"; sudo pfctl -q -f "$work/pf929.conf" 2>/dev/null; sudo pfctl -q -e 2>/dev/null
tar -czf "$work/app.tar.gz" -C "$(dirname "$APP")" TauriAppleProbe.app
mkdir -p "$W/targz" "$W/targzq"; tar -xzf "$work/app.tar.gz" -C "$W/targz"; tar -xzf "$work/app.tar.gz" -C "$W/targzq"
xattr -w com.apple.quarantine "$Q" "$W/targzq/TauriAppleProbe.app"
step "spctl execute app from app.tar.gz" spctl --assess --type execute -vv "$W/targz/TauriAppleProbe.app"
step "spctl execute app from app.tar.gz, quarantined" spctl --assess --type execute -vv "$W/targzq/TauriAppleProbe.app"
mkdir -p "$W/dmg" "$W/mnt"; bound hdiutil create -quiet -srcfolder "$APP" -volname TauriAppleProbe -fs HFS+ -format UDZO "$W/dmg/n.dmg" >/dev/null 2>&1
xattr -w com.apple.quarantine "$Q" "$W/dmg/n.dmg"
bound hdiutil attach -nobrowse -readonly -mountpoint "$W/mnt" "$W/dmg/n.dmg" >/dev/null 2>&1
step "spctl execute app on dmg" spctl --assess --type execute -vv "$W/mnt/TauriAppleProbe.app"
step "spctl open dmg" spctl --assess --type open --context context:primary-signature -vv "$W/dmg/n.dmg"
echo "=====INIX-929-RESULTS-END====="
exit 0
