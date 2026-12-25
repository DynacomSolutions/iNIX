#!/usr/bin/env python3 -I
"""Native Linux `metallib` stand-in backed by scripts/swiftbuild/standins/metal.py (no Wine)."""
import os, sys

HERE = os.path.dirname(os.path.realpath(__file__))
os.execv(sys.executable, [sys.executable, "-I", os.path.join(HERE, "metal.py"), "--as-metallib", *sys.argv[1:]])
