#!/bin/bash
# 10.INIX-713: Mac oracle for the sandbox extension that secinitd issues for the Catalyst app's container root
# (docs/research/inix-713-dxrun-sandbox-extensions.md). Observed behaviour only: our own client program (oracle713/sbext.c) calls the
# extension issue/consume/release API as Apple's open-source WebKit declares it and prints the tokens and answers; then the Catalyst
# lab app runs for 5 s while the unified log of secinitd, the app, libsystem_secinit and the Sandbox is streamed, and the lines that
# name an extension are kept. Nothing is disassembled; only Apple's command-line tools and our program run.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle713.sh. Output is between "=== INIX-713" markers.
cd "$(dirname "$0")/../.." || exit 1
R=$PWD W=$(mktemp -d /tmp/inix-713.XXXXXX)
bound() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }  # macOS has no timeout(1)
sec() { echo "=== INIX-713 $1"; }
sec HOST; sw_vers; uname -a; id
sec BUILD
bound 120 clang -Wall -o "$W/sbext" "$R/scripts/darwinuser/oracle713/sbext.c" -lbsm 2>&1 && echo built
mkdir -p "$W/dir"
sec "SBEXT $W/dir"
bound 60 "$W/sbext" "$W/dir" 2>&1
sec "SBEXT /tmp"
bound 60 "$W/sbext" /tmp 2>&1 | grep -E '^(issue_file\(|  token|consume issued)' 
sec "SBEXT home"
mkdir -p "$HOME/inix713dir"; bound 60 "$W/sbext" "$HOME/inix713dir" 2>&1 | grep -E '^(issue_file\(|  token|  fields|consume)'

PRED='process == "secinitd" OR process == "IOSLab" OR process == "CatalystLab" OR sender == "Sandbox" OR sender == "libsystem_secinit.dylib" OR sender == "libsandbox.1.dylib" OR sender == "libsystem_sandbox.dylib" OR subsystem == "com.apple.secinit" OR subsystem == "com.apple.sandbox"'
d=$W/catalyst; mkdir -p "$d" && ditto -x -k "$R/examples/runtime-artefacts/CatalystLab-maccatalyst-adhoc-min26.zip" "$d"
app=$(ls -d "$d"/*.app | head -1); exe="$app/Contents/MacOS/$(defaults read "$app/Contents/Info" CFBundleExecutable)"
sec "CATALYST $exe"
log stream --style compact --level debug --predicate "$PRED" > "$W/cat.log" 2>&1 & lp=$!
sleep 2; t0=$(date +%s)
chmod +x "$exe"; "$exe" > "$W/cat.out" 2>&1 & ap=$!
sleep 5
if kill -0 $ap 2>/dev/null; then echo "alive after 5 s"; kill -TERM $ap; fi
wait $ap; echo "exit $?"
sleep 2; kill $lp 2>/dev/null; wait $lp 2>/dev/null
echo "--- log lines that name an extension or the container ($(wc -l < "$W/cat.log") lines in all)"
grep -v '^Filtering' "$W/cat.log" | grep -v -E 'FrontBoard|SceneExtension|securityd:' | grep -i -E 'extension|consum|issue|token|Containers/uk\.co\.dynacom|launchservices|AppSandbox' | cut -c1-400 | head -200
echo "--- the app's and secinitd's lines of the stream, without FrontBoard and securityd"
grep -v '^Filtering' "$W/cat.log" | grep -E ' (IOSLab|secinitd)\[' | grep -v -E 'FrontBoard|SceneExtension|securityd:|system image:' | cut -c1-300 | head -150
sec "LOG SHOW extension lines, last 3m"
bound 120 log show --last 3m --style compact --info --debug --predicate '(eventMessage CONTAINS[c] "sandbox extension" OR eventMessage CONTAINS[c] "sandbox token" OR eventMessage CONTAINS[c] "issue-extension" OR eventMessage CONTAINS[c] "consume") AND (process == "secinitd" OR process == "IOSLab" OR process == "kernel")' 2>&1 | cut -c1-400 | tail -120
sec END
rm -rf "$W" "$HOME/inix713dir"
exit 0
