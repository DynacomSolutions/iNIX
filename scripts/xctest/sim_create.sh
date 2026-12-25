#!/bin/bash
# Prints the UDID of a new simulator: $1 is the device name, $2 the platform (iOS default, tvOS or watchOS; 10.INIX-495), $3 the preferred device type name
# (default iPhone 17, Apple TV 4K (3rd generation), Apple Watch Series 11 (46mm)); falls back to the newest device type of that family. Runs on the macOS VM only (2.INIX-195, 2.INIX-186).
P="${2:-iOS}"
case "$P" in iOS) F=iPhone; W="iPhone 17";; tvOS) F="Apple TV"; W="Apple TV 4K (3rd generation)";; watchOS) F="Apple Watch"; W="Apple Watch Series 11 (46mm)";; *) echo "unknown platform $P" >&2; exit 2;; esac
W="${3:-$W}"
J="$(xcrun simctl list -j runtimes)"
RT=$(python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith(sys.argv[1])];print(r[-1]["identifier"])' "$P" <<<"$J")
DT=$(python3 -c 'import json,sys;rt=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith(sys.argv[1])][-1];t=[d for d in rt["supportedDeviceTypes"] if d["name"].startswith(sys.argv[2])];print(next((d for d in t if d["name"]==sys.argv[3]),t[-1])["identifier"])' "$P" "$F" "$W" <<<"$J")
xcrun simctl create "$1" "$DT" "$RT"
