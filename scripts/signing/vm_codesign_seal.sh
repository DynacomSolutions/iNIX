#!/bin/bash
# 3.INIX-228: Apple's codesign on the iOS-layout app of scripts/signing/seal_fixture.py, signed three ways: by Apple nested code first (what Swift Build does), by Apple with --deep,
# and by the Linux stand-in (docs/research/artifacts/inix-228/standin.zip, read as it is). Prints each CodeResources between markers for `seal_fixture.py compare`, the nested-code
# requirements, the hash types of the code directories, and Apple's verdict on every tree.
set -u
A=$(cd "${1:-docs/research/artifacts/inix-228}" && pwd)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cd "$W" || exit 1
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
N="Frameworks/Fw.framework PlugIns/Ext.appex Frameworks/libswiftCore.dylib"
for t in apple deep standin; do mkdir $t; done
ditto -x -k "$A/unsigned.zip" apple; ditto -x -k "$A/unsigned.zip" deep; ditto -x -k "$A/standin.zip" standin || exit 1
for n in $N; do codesign --force --sign - apple/App.app/$n; done; codesign --force --sign - apple/App.app
codesign --force --deep --sign - deep/App.app
for t in apple deep standin; do
  echo "##### $t"
  echo "=====CR-BEGIN====="; plutil -convert xml1 -o - $t/App.app/_CodeSignature/CodeResources; echo "=====CR-END====="
  run codesign --verify --deep --strict --verbose=4 $t/App.app
  run codesign -d -vvv -r- $t/App.app
  for n in $N; do
    run codesign --verify --strict --verbose=4 $t/App.app/$n
    run codesign -d -vvv -r- $t/App.app/$n
    [ -f $t/App.app/$n/_CodeSignature/CodeResources ] && { echo "=====NESTED-CR $t $n====="; plutil -p $t/App.app/$n/_CodeSignature/CodeResources; }
  done
done
# installd-style: Apple's verifier on the app with a nested file changed after sealing, for each tree
for t in apple standin; do cp -R $t t$t; echo x >> t$t/App.app/Frameworks/libswiftCore.dylib; echo "##### tamper $t"; run codesign --verify --deep --strict t$t/App.app; done
