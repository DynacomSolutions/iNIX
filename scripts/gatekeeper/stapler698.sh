#!/bin/bash
# 12.INIX-698: the Mac's answer today for the three `stapler validate` rows that live698.py runs on Linux: the two notarised Catalyst apps
# (examples/runtime-artefacts) and the notarised dmg (docs/research/artifacts/inix-591). Plain `stapler validate` as gatekeeper.yml's rows
# run it, then `-v`, whose output names the CloudKit look-up. Runs via workflow xctest-oracle.yml (script input); always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix698"; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-698 HOST"; sw_vers; uname -m; xcodebuild -version; date -u
for N in CatalystLab-maccatalyst-devid-notarised CatalystLab-maccatalyst-devid-notarised-min26; do
  Z="examples/runtime-artefacts/$N.zip"; mkdir -p "$W/$N"; ditto -x -k "$Z" "$W/$N"
  echo "=== INIX-698 APP $N"; shasum -a 256 "$Z"
  echo "--- stapler validate"; xcrun stapler validate "$W/$N/IOSLab.app" 2>&1; echo "exit $?"
  echo "--- stapler validate -v"; xcrun stapler validate -v "$W/$N/IOSLab.app" 2>&1 | tail -40; echo "exit ${PIPESTATUS[0]}"
done
D=docs/research/artifacts/inix-591/CatalystLab-notarised.dmg; mkdir -p "$W/dmg"; cp "$D" "$W/dmg/"
echo "=== INIX-698 DMG"; shasum -a 256 "$D"
echo "--- stapler validate"; xcrun stapler validate "$W/dmg/CatalystLab-notarised.dmg" 2>&1; echo "exit $?"
echo "--- stapler validate -v"; xcrun stapler validate -v "$W/dmg/CatalystLab-notarised.dmg" 2>&1 | tail -40; echo "exit ${PIPESTATUS[0]}"
echo "=== INIX-698 END"
