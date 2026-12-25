#!/usr/bin/env python3 -I
"""Linux `lsregister` stand-in (3.INIX-189): the one form Swift Build's RegisterWithLaunchServices task runs for a macOS app, `lsregister -f -R -trusted PATH`.

There is no LaunchServices database on Linux, so nothing is registered: the stand-in checks that PATH is a bundle folder and says so. Any other command line is
refused. Swift Build finds it through DEVELOPER_DIR/usr/bin (patch 0008 looks it up on the executable search path before its absolute /System/Library path).
"""
import os, sys

if len(sys.argv) != 5 or sys.argv[1:4] != ["-f", "-R", "-trusted"]:
    sys.exit("lsregister stand-in: only `lsregister -f -R -trusted PATH` is supported")
if not os.path.isdir(sys.argv[4]):
    sys.exit(f"lsregister stand-in: {sys.argv[4]} is not a bundle folder")
print(f"lsregister stand-in: not registered (no LaunchServices on Linux): {sys.argv[4]}")
