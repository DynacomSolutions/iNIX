#!/usr/bin/env python3
# 14.INIX-807 gate: CoreAnimation's main display as an app reads it (fixtures/screenprobe.m, SCREENPROBE_DIRECT=1) under sim-launch equals the
# Mac's (xctest-oracle run of scripts/darwinuser/oracle807.sh, first device: iPhone 17 Pro). uniqueId is left out: CoreSimulator makes a new
# one for every device, the iNIX stand-in has a fixed one.
#   cadisplay_eq.py MAC_CAPTURE LINUX_OUTPUT   (exit 0: equal; 1: a difference, printed)
import sys
def lines(p, first_device_only):
    out = []
    for l in open(p, errors="replace"):
        l = l.strip()
        if first_device_only and out and l.startswith("--- screenprobe"): break
        if l.startswith("screenprobe: direct cadisplay") and " uniqueId " not in l: out.append(l)
    return out
mac, lin = lines(sys.argv[1], True), lines(sys.argv[2], False)
if not mac: sys.exit("cadisplay_eq: no Mac lines in %s" % sys.argv[1])
if mac == lin:
    print("cadisplay_eq: %d lines equal" % len(mac)); sys.exit(0)
for a, b in zip(mac + [""] * len(lin), lin + [""] * len(mac)):
    if a != b: print("mac:   %s\nlinux: %s" % (a, b))
sys.exit(1)
