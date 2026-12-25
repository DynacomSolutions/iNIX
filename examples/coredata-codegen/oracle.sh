#!/bin/bash
# 4.INIX-608: real momc on the fixtures of this folder, the reference for the Linux stand-in (scripts/swiftbuild/standins/momc.py).
#   oracle.sh OUT     (on a Mac; apple-tools-oracle.yml mode momcgen runs it on Xcode 26 and Xcode 27)
# The calls are the ones Swift Build makes (SWBApplePlatform/CoreDataCompiler.swift, CoreData.xcspec): code generation
#   momc [--dry-run] --action generate [--swift-version V] --sdkroot SDK --iphoneos-deployment-target T --module M MODEL OUTDIR
# and the compile `momc --sdkroot SDK --iphoneos-deployment-target T --module M MODEL RESOURCES/`. Inputs are absolute, as Swift Build passes them.
# Older, CustomAttr, DateDefault, EmptyModel, Imports: the older model shapes of a real project, written by hand (attributes without usesScalarValueType, layout <elements>, empty .xccurrentversion, compoundIndexes, customClassName on a plain attribute).
# Flat: Codegen 2 without the hierarchy, so that its .omo can be compared. Index*: what decides how indexed="YES" and compoundIndexes compile (tools version, minimum tools version, language, OS versions).
# Writes OUT/<case>/{dry.txt,dry.err,gen.err,exit.txt,gen/...,res/...}, then prints OUT as a gzip tar between =====BEGIN/END momcgen.tgz===== markers.
set -u
H=$(cd "$(dirname "$0")" && pwd); O=$1; rm -rf "$O"; mkdir -p "$O"; O=$(cd "$O" && pwd)
SDK=$(xcrun --sdk iphoneos --show-sdk-path); M=$(xcrun -f momc)
{ sw_vers; xcodebuild -version; echo "momc=$M"; } > "$O/versions.txt" 2>&1; cat "$O/versions.txt"
for model in Codegen.xcdatamodeld Plain.xcdatamodeld Extra.xcdatamodeld Single.xcdatamodel Older.xcdatamodeld CustomAttr.xcdatamodeld DateDefault.xcdatamodeld EmptyModel.xcdatamodeld Imports.xcdatamodeld Flat.xcdatamodeld IndexA.xcdatamodeld IndexB.xcdatamodeld IndexC.xcdatamodeld IndexD.xcdatamodeld IndexE.xcdatamodeld IndexF.xcdatamodeld IndexG.xcdatamodeld IndexH.xcdatamodeld IndexI.xcdatamodeld; do
  b=${model%.*}
  # s5, s6: SWIFT_VERSION 5 and 6 with a module (a package target, an app target); none: no --swift-version; nomod: no --module
  for v in s5 s6 none nomod; do
    case $v in s5) sv=(--swift-version 5); mo=(--module CodegenKit);; s6) sv=(--swift-version 6); mo=(--module CodegenKit);;
               none) sv=(); mo=(--module CodegenKit);; nomod) sv=(--swift-version 5); mo=();; esac
    c=$O/gen-$b-$v; mkdir -p "$c/gen"
    (cd "$H" && "$M" --dry-run --action generate ${sv[@]+"${sv[@]}"} --sdkroot "$SDK" --iphoneos-deployment-target 17.0 ${mo[@]+"${mo[@]}"} "$H/$model" "$c/gen/$b") > "$c/dry.txt" 2> "$c/dry.err"; echo "dry $?" > "$c/exit.txt"
    (cd "$H" && "$M" --action generate ${sv[@]+"${sv[@]}"} --sdkroot "$SDK" --iphoneos-deployment-target 17.0 ${mo[@]+"${mo[@]}"} "$H/$model" "$c/gen/$b") > "$c/gen.out" 2> "$c/gen.err"; echo "gen $?" >> "$c/exit.txt"
  done
  for v in mod nomod; do
    c=$O/compile-$b-$v; mkdir -p "$c/res"
    mo=(--module CodegenKit); [ $v = nomod ] && mo=()
    (cd "$H" && "$M" --sdkroot "$SDK" --iphoneos-deployment-target 17.0 ${mo[@]+"${mo[@]}"} "$H/$model" "$c/res/") > "$c/out.txt" 2> "$c/err.txt"; echo "compile $?" > "$c/exit.txt"
  done
done
echo "ROOT $O" > "$O/root.txt"; echo "FIXTURES $H" >> "$O/root.txt"
(cd "$O" && find . -type f | sort | while read -r f; do echo "$(shasum -a 256 < "$f" | cut -c1-16) $(wc -c < "$f" | tr -d ' ') $f"; done)
printf '=====BEGIN momcgen.tgz=====\n'; tar -C "$O" -czf - . | base64 | fold -w 200; printf '=====END momcgen.tgz=====\n'
