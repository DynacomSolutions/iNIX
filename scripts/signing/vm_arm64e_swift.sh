#!/bin/bash
# 7.INIX-448: Linux-built arm64e Swift objects (plain swiftc 6.4.1 and rewritten by scripts/lld-arm64e/swift_ptrauth_ir.py), linked by Apple ld (and by lld when given) and run.
# Usage: vm_arm64e_swift.sh DIR (DIR holds objs/NAME.o and, optionally, lld/NAME). Every rc is kept: a crash is evidence.
set -u
A=$(cd "$1" && pwd); W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
xcodebuild -version; sw_vers
SP=$(xcrun --sdk macosx --show-sdk-path); SV=$(xcrun --sdk macosx --show-sdk-version)
for o in "$A"/objs/*.o; do
  n=$(basename "$o" .o); echo "=== $n"
  run xcrun ld -arch arm64e -platform_version macos 26.0 "$SV" -syslibroot "$SP" -lSystem -framework Foundation -L"$SP/usr/lib/swift" "$o" -o "$W/apple-$n"
  run xcrun dyld_info -fixups "$W/apple-$n"
  run codesign -s - -f "$W/apple-$n"
  echo "RUN apple-ld $n"; run "$W/apple-$n"
  if [ -f "$A/lld/$n" ]; then cp "$A/lld/$n" "$W/lld-$n"; run codesign -s - -f "$W/lld-$n"; echo "RUN lld $n"; run "$W/lld-$n"; fi
done
sleep 3
echo "##### crash reports of the images above"
for r in $(ls -t ~/Library/Logs/DiagnosticReports/apple-*.ips ~/Library/Logs/DiagnosticReports/lld-*.ips 2>/dev/null | head -12); do echo "== $r"; python3 -c 'import json,sys
t=open(sys.argv[1]).read().split("\n",1)[1]; d=json.loads(t)
print("exception", d.get("exception"))
th=d["threads"][d.get("faultingThread",0)]; img=d["usedImages"]
for f in th["frames"][:12]:
  print("  ", img[f["imageIndex"]].get("name"), hex(f["imageOffset"]), f.get("symbol"))' "$r" 2>&1; done
for src in "$PWD"/scripts/lld-arm64e/swfix/*.swift; do b=$(basename "$src" .swift); echo "=== Apple swiftc control $b"
  run xcrun swiftc -target arm64e-apple-macos26.0 "$src" -o "$W/control-$b"
  echo "RUN apple-swiftc control $b"; run "$W/control-$b"
done
