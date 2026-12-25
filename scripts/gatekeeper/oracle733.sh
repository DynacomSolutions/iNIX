#!/bin/bash
# 10.INIX-733 Mac oracle: where does the Mac's `accepted` for the unstapled IOSLab on the mounted notarised dmg come from?
# The app inside docs/research/artifacts/inix-591/CatalystLab-notarised.dmg carries no stapled ticket; its two cdhashes are only in the
# dmg's stapled ticket. Two sources can make syspolicyd call it notarised: Apple's online ticket look-up (api.apple-cloudkit.com, 698),
# or the dmg's stapled ticket, registered when the image is attached or assessed.
#   MODE=offline (default): CloudKit's name is sent to 0.0.0.0 in /etc/hosts first, so the online look-up cannot answer.
#   MODE=online: the network is left alone.
# Steps, on a fresh ephemeral VM each run: spctl on a copy of the app read out of the dmg by dmg_read.py (no hdiutil, so nothing is
# registered yet), then hdiutil attach of the quarantined dmg, spctl on the mounted app and on the copy again, spctl --type open on the
# dmg, detach. Run by xctest-oracle.yml (script input: this file, or oracle733-online.sh). Changes only the ephemeral job VM; exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
MODE=${MODE:-offline}
W="${RUNNER_TEMP:-/tmp}/inix733"; rm -rf "$W"; mkdir -p "$W"
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1 | sed "s#$W#\$W#g"; echo "exit: ${PIPESTATUS[0]}"; }
Q="0083;$(printf '%x' "$(date +%s)");Safari;"
DMG=docs/research/artifacts/inix-591/CatalystLab-notarised.dmg
echo "=====INIX-733-RESULTS-BEGIN====="
step host sh -c "sw_vers; uname -m; spctl --status; echo mode=$MODE"
TK=/var/db/SystemPolicyConfiguration/Tickets
tickets() { sudo sqlite3 "$TK" "select count(*) from hashes; select lower(hex(hash)) from hashes where lower(hex(hash)) in ('0243a616c34d522ba4917664f5612a46967ec62f','8e89191ee9dc323e62bc527795825b2cfc6554cc','2c045cf8fda9ebdeb96addf2d1d21a5147907615');"; }
step "tickets at start" tickets
if [ "$MODE" = offline ]; then
  # the name and Apple's 17.0.0.0/8 both blocked (pf), so neither a cached address nor a hard-coded one reaches Apple
  step "block cloudkit" sh -c 'echo "0.0.0.0 api.apple-cloudkit.com" | sudo tee -a /etc/hosts >/dev/null; sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder; dscacheutil -q host -a name api.apple-cloudkit.com | grep -E "^ip_address" | head -n 2
    printf "block drop out quick inet from any to 17.0.0.0/8\nblock drop out quick inet6 from any to 2403:300::/32\n" > /tmp/pf733.conf; sudo pfctl -q -f /tmp/pf733.conf 2>&1 | tail -n 2; sudo pfctl -q -e 2>&1 | tail -n 1
    curl -s -m 8 -o /dev/null -w "curl 17.248.224.13: %{http_code}\n" --resolve api.apple-cloudkit.com:443:17.248.224.13 https://api.apple-cloudkit.com/; true'
fi
step "copy out of the dmg (dmg_read.py, no attach)" sh -c "/usr/bin/python3 -c 'import sys; sys.path[:0] = [\"scripts/gatekeeper\", \"scripts/hfsdmg\"]; import dmg_read; dmg_read.extract_apps(sys.argv[1], sys.argv[2])' '$DMG' '$W/copy' 2>&1 | tail -n 3; ls '$W/copy'; xattr -lr '$W/copy' | head -n 3"
step "spctl execute copy, before attach" spctl --assess --type execute -vv "$W/copy/IOSLab.app"
cp "$DMG" "$W/n.dmg"; xattr -w com.apple.quarantine "$Q" "$W/n.dmg"
step "hdiutil attach" sh -c "hdiutil attach -nobrowse -readonly -mountpoint '$W/mnt' '$W/n.dmg' | tail -n 1"
step "tickets after attach" tickets
step "spctl execute app on dmg" spctl --assess --type execute -vv "$W/mnt/IOSLab.app"
step "spctl execute copy, after attach" spctl --assess --type execute -vv "$W/copy/IOSLab.app"
step "hdiutil detach" hdiutil detach "$W/mnt"
step "spctl execute copy, after detach" spctl --assess --type execute -vv "$W/copy/IOSLab.app"
step "spctl open dmg" spctl --assess --type open --context context:primary-signature -vv "$W/n.dmg"
step "spctl execute copy, after open dmg" spctl --assess --type execute -vv "$W/copy/IOSLab.app"
step "tickets at end" tickets
step "log show syspolicyd ticket" sh -c "log show --last 10m --predicate 'process == \"syspolicyd\"' --style compact 2>&1 | grep -iE 'ticket|cloudkit|stapl' | grep -v 'notarization daemon: 3' | sed -E 's/^[0-9-]+ [0-9:.]+ +//' | cut -c1-240 | tail -n 30"
echo "=====INIX-733-RESULTS-END====="
exit 0
