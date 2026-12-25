#!/bin/bash
# 7.INIX-206: pointer authentication, patched ld64.lld against Apple ld (Xcode 26.0). Usage: vm_arm64e_pac.sh ARTEFACT_DIR (holds objs/ and lld/ from scripts/lld-arm64e/pac_build.py).
# Apple ld links the same arm64e objects with the same arguments; Apple's dyld_info, otool, objdump, vtool and codesign read both outputs; every binary is then run where macOS allows.
# 7.INIX-429: with a second argument (abi_build.py output: variants.json, objs/, lld/) it also checks the ptrauth ABI version rule over more output kinds and platforms, runs the lld-linked executables unpatched, and bisects the Swift crash.
# Every rc is kept: a refusal is evidence. The Apple-linked binaries come back as a base64 tar between markers.
# 10.INIX-724: on Linux scripts/darwinuser/pac724.py runs this same script with xcrun, codesign, arch, lldb and simctl on PATH as shims
# that run Apple's tools under dxrun, and INIX_EXEC runs each Mach-O that run() is given under dxrun. On the Mac INIX_EXEC is unset.
set -u
A=${1:-docs/research/artifacts/inix-206}; A=$(cd "$A" && pwd); B=${2:-}; [ -z "$B" ] || B=$(cd "$B" && pwd); R=$PWD; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
run() { echo "--- $*"; if [ -n "${INIX_EXEC:-}" ] && [ -f "$1" ]; then "$INIX_EXEC" "$@"; else "$@"; fi 2>&1; echo "rc=$?"; }
mkdir -p "$W/apple" "$W/native" "$W/signed"
echo "##### host"
xcodebuild -version; sw_vers; uname -a
run nvram boot-args
run sysctl kern.bootargs hw.optional.arm64 hw.cpusubtype hw.cputype
run csrutil status
run sudo -n true
run xcrun ld -version_details
run xcrun --find dyld_info
# bash 3.2 on macOS: no associative arrays
sdk_of() { case $1 in macos) echo macosx;; ios) echo iphoneos;; iossim) echo iphonesimulator;; esac; }
plat_of() { case $1 in iossim) echo ios-simulator;; *) echo "$1";; esac; }
for s in macosx iphoneos iphonesimulator; do echo "sdk $s $(xcrun --sdk $s --show-sdk-version) $(xcrun --sdk $s --show-sdk-path)"; done
echo "##### apple ld"
for o in "$A"/objs/*.o; do
  b=$(basename "$o" .o); name=${b%-*}; p=${b##*-}; s=$(sdk_of "$p"); SP=$(xcrun --sdk "$s" --show-sdk-path); SV=$(xcrun --sdk "$s" --show-sdk-version)
  for kind in exe dylib; do
    extra=(); [ $kind = dylib ] && extra=(-dylib -install_name @rpath/libpac.dylib)
    run xcrun ld -arch arm64e -platform_version "$(plat_of "$p")" 26.0 "$SV" -syslibroot "$SP" -lSystem -framework Foundation -L"$SP/usr/lib/swift" ${extra[@]+"${extra[@]}"} "$o" -o "$W/apple/$name-$p.$kind"
  done
done
ls -l "$W/apple"
echo "##### native: Apple clang, arm64e and arm64 control"
run xcrun clang -arch arm64e -mmacos-version-min=26.0 "$R/scripts/lld-arm64e/pac.m" -framework Foundation -o "$W/native/pac-native.arm64e"
printf '#include <stdio.h>\nint main(void){puts("plain arm64");return 0;}\n' > "$W/native/plain.c"
run xcrun clang -arch arm64 -mmacos-version-min=26.0 "$W/native/plain.c" -o "$W/native/plain.arm64"
run xcrun clang -arch arm64e -mmacos-version-min=26.0 "$W/native/plain.c" -o "$W/native/plain.arm64e"
run xcrun clang -arch arm64e -mmacos-version-min=26.0 -c "$R/scripts/lld-arm64e/pac.m" -o "$W/native/pac-native.o"
run xcrun ld -arch arm64e -platform_version macos 26.0 "$(xcrun --sdk macosx --show-sdk-version)" -syslibroot "$(xcrun --sdk macosx --show-sdk-path)" -lSystem -framework Foundation "$W/native/pac-native.o" -o "$W/native/pac-native-ld.arm64e"
echo "##### objects (ptrauth ABI version is in the cpusubtype: USR00 is version 0, USR01 is 1)"
for o in "$A"/objs/*.o "$W"/native/pac-native.o; do echo "--- $(basename "$o")"; xcrun otool -hv "$o" 2>&1 | tail -1; done
echo "##### inspect"
for f in "$A"/lld/* "$W"/apple/* "$W"/native/pac-native.arm64e "$W"/native/pac-native-ld.arm64e; do
  [ -f "$f" ] || continue
  case $f in "$A"/lld/*) who=lld;; "$W"/native/*) who=native;; *) who=apple;; esac
  echo "=== $who $(basename "$f")"
  run xcrun lipo -info "$f"
  run xcrun otool -hv "$f"
  run xcrun vtool -show-build "$f"
  run xcrun dyld_info -fixups "$f"
  run xcrun dyld_info -validate_only "$f"
  run xcrun objdump --macho --chained-fixups "$f"
  run xcrun otool -l "$f"
  run xcrun otool -tv -s __TEXT __auth_stubs "$f"
  run xcrun otool -s __DATA_CONST __auth_got "$f"
  run xcrun otool -s __DATA_CONST __auth_ptr "$f"
  run xcrun otool -s __DATA __auth_ptr "$f"
  run xcrun otool -s __DATA_CONST __cfstring "$f"
done
echo "##### codesign (ad hoc, Apple's codesign) and run"
for f in "$A"/lld/*.exe "$W"/apple/*.exe "$W"/native/pac-native.arm64e "$W"/native/pac-native-ld.arm64e "$W"/native/plain.arm64 "$W"/native/plain.arm64e; do
  [ -f "$f" ] || continue
  case $f in "$A"/lld/*) who=lld;; "$W"/native/*) who=native;; *) who=apple;; esac
  g=$W/signed/$who-$(basename "$f"); cp "$f" "$g"
  echo "=== $who $(basename "$f")"
  run codesign -dv "$g"
  run codesign -s - -f "$g"
  run codesign --verify --strict --verbose=2 "$g"
  case $f in *macos*|*native*)
    run "$g"
    run arch -arm64e "$g"
    run arch -arm64 "$g";;
  esac
done
echo "##### ptrauth ABI version experiment: rewrite the cpusubtype word (offset 8) and re-sign, then run"
patchsub() { python3 -c 'import struct,sys; f=open(sys.argv[1],"r+b"); f.seek(8); f.write(struct.pack("<I",int(sys.argv[2],16)))' "$1" "$2"; }
for t in lld:"$A"/lld/pac-macos.exe:81000002 lld:"$A"/lld/pacsw-macos.exe:81000002 apple:"$W"/apple/pac-macos.exe:80000002; do
  who=${t%%:*}; r=${t#*:}; f=${r%:*}; v=${r##*:}; g=$W/signed/abi-$who-$v-$(basename "$f"); cp "$f" "$g"; patchsub "$g" "$v"
  echo "=== $who $(basename "$f") with cpusubtype 0x$v"
  run xcrun otool -hv "$g"
  run codesign -s - -f "$g"
  date '+%Y-%m-%d %H:%M:%S' > "$W/t0"
  run "$g"
  [ "$v" = 80000002 ] && { echo "--- unified log around the kill"; sudo -n /usr/bin/log show --start "$(cat "$W/t0")" --style compact --predicate 'process == "kernel" OR process == "amfid" OR process == "taskgated-helper"' 2>&1 | grep -iE 'arm64e|ptrauth|abi|amfi|abort|kill|preview' | head -20; }
done
if [ -n "$B" ]; then
echo "##### INIX-429 unpatched lld-linked macOS executable (header as written by the linker)"
g=$W/signed/unpatched-pac-macos.exe; cp "$A/lld/pac-macos.exe" "$g"
run xcrun otool -hv "$g"
run codesign -s - -f "$g"
run "$g"
echo "##### INIX-429 ptrauth ABI version rule: Apple ld against the patched ld64.lld per output kind and platform"
mkdir -p "$W/abi" "$W/abisigned"
python3 -c 'import json,sys
for v in json.load(open(sys.argv[1])): print(v["name"], v["sdk"], v["platform"], v["min"], v["apple_only"], v["obj"], ",".join(v["extra"]))' "$B/variants.json" > "$W/variants.txt"
while read -r name sdk plat mn aonly obj extra; do
  SP=$(xcrun --sdk "$sdk" --show-sdk-path); SV=$(xcrun --sdk "$sdk" --show-sdk-version)
  libs=(-lSystem -framework Foundation); case $extra in *-kext*|*-preload*) libs=(-undefined dynamic_lookup);; esac
  echo "=== $name"
  run xcrun ld -arch arm64e -platform_version "$plat" "$mn" "$SV" -syslibroot "$SP" ${libs[@]+"${libs[@]}"} ${extra:+$(echo "$extra" | tr , ' ')} "$B/objs/$obj" -o "$W/abi/$name"
  if [ -f "$W/abi/$name" ]; then echo "ABI apple $name $(xcrun otool -hv "$W/abi/$name" | tail -1)"; else echo "ABI apple $name (no output)"; fi
  if [ -f "$B/lld/$name" ]; then echo "ABI lld $name $(xcrun otool -hv "$B/lld/$name" | tail -1)"; else echo "ABI lld $name (not linked by lld)"; fi
  case $name in exe-macos*)
    for who in apple lld; do
      if [ $who = apple ]; then f=$W/abi/$name; else f=$B/lld/$name; fi
      g=$W/abisigned/$who-$name; cp "$f" "$g"; codesign -s - -f "$g" >/dev/null 2>&1
      echo "--- run $who $name"; run "$g"
    done;;
  esac
done < "$W/variants.txt"
echo "##### INIX-429 Swift crash bisect: swiftc 6.4.1 (Linux) objects, linked by Apple ld and by lld; Apple swiftc as control"
tmo() { "$@" & local p=$!; ( sleep 90; kill -9 $p 2>/dev/null ) & local w=$!; wait $p; local r=$?; kill $w 2>/dev/null; return $r; }
SPM=$(xcrun --sdk macosx --show-sdk-path); SVM=$(xcrun --sdk macosx --show-sdk-version)
for o in "$B"/swb-*.o; do
  n=$(basename "$o" .o); n=${n#swb-}
  echo "=== swift $n"
  run xcrun ld -arch arm64e -platform_version macos 26.0 "$SVM" -syslibroot "$SPM" -lSystem -framework Foundation -L"$SPM/usr/lib/swift" "$o" -o "$W/abi/swb-$n"
  for who in apple lld; do
    if [ $who = apple ]; then f=$W/abi/swb-$n; else f=$B/lld/swb-$n; fi
    g=$W/abisigned/swb-$who-$n; cp "$f" "$g"; codesign -s - -f "$g" >/dev/null 2>&1
    echo "--- run $who $n"; run "$g"
  done
  run xcrun swiftc -target arm64e-apple-macos26.0 "$R/scripts/lld-arm64e/swbisect/$n.swift" -o "$W/abi/swc-$n"
  echo "--- run Apple swiftc $n"; run "$W/abi/swc-$n"
done
n=s1_print
echo "##### INIX-429 Swift crash detail on $n (lld-linked and Apple-linked)"
for who in apple lld; do
  g=$W/abisigned/swb-$who-$n
  echo "=== lldb $who"
  run tmo lldb -b -o run -o 'bt 12' -o 'register read pc lr sp x0 x1 x16 x17' -o 'disassemble -p -c 8' -o 'image list' -- "$g"
  run xcrun otool -l "$g"
  run xcrun dyld_info -fixups "$g"
  run xcrun dyld_info -validate_only "$g"
done
echo "--- Apple swiftc control s1_print"
run xcrun otool -hv "$W/abi/swc-$n"
run xcrun dyld_info -fixups "$W/abi/swc-$n"
run xcrun otool -l "$W/abi/swc-$n"
echo "--- diagnostic reports"
ls -lt ~/Library/Logs/DiagnosticReports 2>&1 | head -8
for r in $(ls -t ~/Library/Logs/DiagnosticReports/swb-apple-s[2356]* 2>/dev/null | head -4); do echo "== $r"; python3 -c 'import json,sys
t=open(sys.argv[1]).read().split("\n",1)[1]; d=json.loads(t)
print("exception", d.get("exception"), "termination", d.get("termination"), "faultingThread", d.get("faultingThread"))
th=d["threads"][d.get("faultingThread",0)]
img=d["usedImages"]
for f in th["frames"][:12]:
  i=f["imageIndex"]; print("  ", img[i].get("name"), hex(f["imageOffset"]), f.get("symbol"))
print("esr", th.get("threadState",{}).get("esr"), "pc", th.get("threadState",{}).get("pc"), "far", th.get("threadState",{}).get("far"))' "$r" 2>&1; done
echo "##### INIX-429 compiler comparison: Apple swiftc objects against the Linux swiftc objects"
run xcrun swiftc --version
for n in s2_final s5_closure; do
  run xcrun swiftc -target arm64e-apple-macos26.0 -emit-object -parse-as-library "$R/scripts/lld-arm64e/swbisect/$n.swift" -o "$W/abi/swo-$n.o" 2>&1
  [ -f "$W/abi/swo-$n.o" ] || xcrun swiftc -target arm64e-apple-macos26.0 -c "$R/scripts/lld-arm64e/swbisect/$n.swift" -o "$W/abi/swo-$n.o"
  for who in apple linux; do
    if [ $who = apple ]; then o=$W/abi/swo-$n.o; else o=$B/swb-$n.o; fi
    echo "=== $who $n object"
    run xcrun otool -hv "$o"
    run xcrun otool -rv "$o"
    run xcrun otool -tvV "$o"
    run xcrun otool -s __DATA __const "$o"
    run xcrun otool -s __DATA __data "$o"
  done
  echo "=== lldb crash of the Linux-object image, Apple-linked: $n"
  run tmo lldb -b -o run -o 'bt 12' -o 'register read pc lr sp x0 x1 x8 x16 x17' -o 'disassemble -p -c 10' -- "$W/abisigned/swb-apple-$n"
done
fi
echo "##### INIX-703 arm64 tools and the PAC probe"
# 10.INIX-703: which binaries the Xcode tool names resolve to, lldb's version, and the 676 PAC probe (static, as committed) plus the same
# probe.s linked dynamically by Apple clang (argc from x0, entry _main), each with its two tamper forms. The dynamic image comes back in base64.
for t in dyld_info vtool otool lipo lldb; do p=$(xcrun --find $t 2>/dev/null); echo "tool $t $p"; ls -l "$p" 2>&1; file "$p" 2>&1; done
run xcrun lldb --version
P=$R/docs/research/artifacts/inix-676/dxrun/pac676-probe
if [ -f "$P" ]; then
  g=$W/signed/pac676-probe; cp "$P" "$g"; run codesign -s - -f "$g"
  sed -e 's/^_start:/_main:/' -e 's/globl  _start/globl  _main/' -e 's/ldr     x22, \[sp\]  /mov     x22, x0    /' "$R/scripts/darwinuser/pac676/probe.s" > "$W/native/pac703-dyn.s"
  run xcrun clang -arch arm64e -mmacos-version-min=26.0 "$W/native/pac703-dyn.s" -o "$W/native/pac703-dyn"
  run codesign -s - -f "$W/native/pac703-dyn"
  for img in "$g" "$W/native/pac703-dyn"; do
    for a in "" x "x y"; do
      echo "=== pac703 $(basename "$img") [$a]"
      run "$img" $a
    done
  done
  sleep 3
  for r in $(ls -t ~/Library/Logs/DiagnosticReports/pac676-probe* ~/Library/Logs/DiagnosticReports/pac703-dyn* 2>/dev/null | head -6); do echo "== $(basename "$r")"; python3 -c 'import json,sys
t=open(sys.argv[1]).read().split("\n",1)[1]; d=json.loads(t)
th=d["threads"][d.get("faultingThread",0)]; ts=th.get("threadState",{})
print("exception", d.get("exception"), "termination", d.get("termination"))
print("esr", ts.get("esr"), "pc", ts.get("pc"), "far", ts.get("far"))' "$r" 2>&1; done
  if [ -f "$W/native/pac703-dyn" ]; then echo "=====INIX-703-BIN pac703-dyn $(wc -c < "$W/native/pac703-dyn")====="; base64 < "$W/native/pac703-dyn" | fold -w 120; echo "=====INIX-703-BIN-END====="; fi
fi
bash "$R/scripts/darwinuser/lldb705_mac.sh" "$R" "$W" # 10.INIX-705
echo "##### simulator"
run xcrun simctl list runtimes
UD=$(xcrun simctl list -j devices available | python3 -c 'import json,sys
d=json.load(sys.stdin)["devices"]
for rt in sorted(d):
  if "iOS" in rt:
    for x in d[rt]:
      if "iPhone" in x["name"]: print(x["udid"]); sys.exit()')
echo "udid=$UD"
if [ -n "$UD" ]; then
  run xcrun simctl boot "$UD"
  xcrun clang -target arm64-apple-ios26.0-simulator -isysroot "$(xcrun --sdk iphonesimulator --show-sdk-path)" "$W/native/plain.c" -o "$W/native/plain-sim.arm64" 2>&1; codesign -s - -f "$W/native/plain-sim.arm64" >/dev/null 2>&1
  echo "=== sim control: plain arm64 simulator executable"
  run xcrun simctl spawn "$UD" "$W/native/plain-sim.arm64"
  xcrun clang -target arm64e-apple-ios26.0-simulator -isysroot "$(xcrun --sdk iphonesimulator --show-sdk-path)" "$W/native/plain.c" -o "$W/native/plain-sim.arm64e" 2>&1; codesign -s - -f "$W/native/plain-sim.arm64e" >/dev/null 2>&1
  echo "=== sim control: plain arm64e simulator executable linked by Apple ld"
  run xcrun otool -hv "$W/native/plain-sim.arm64e"
  run xcrun simctl spawn "$UD" "$W/native/plain-sim.arm64e"
  for f in "$A"/lld/pac-iossim.exe "$W"/apple/pac-iossim.exe "$A"/lld/pac-ios.exe "$W"/apple/pac-ios.exe; do
    [ -f "$f" ] || continue
    case $f in "$A"/lld/*) who=lld;; *) who=apple;; esac
    g=$W/signed/sim-$who-$(basename "$f"); cp "$f" "$g"; codesign -s - -f "$g" >/dev/null 2>&1
    echo "=== sim $who $(basename "$f")"
    run xcrun simctl spawn "$UD" "$g"
  done
  run xcrun simctl shutdown "$UD"
fi
# Apple-linked images, one base64 block each (the log is the only way back: artefacts do not register on this runner)
for f in "$W"/apple/*; do
  echo "=====INIX-206-BIN $(basename "$f") $(wc -c < "$f")====="
  base64 < "$f" | fold -w 120
done
echo "=====INIX-206-BINARIES-END====="
