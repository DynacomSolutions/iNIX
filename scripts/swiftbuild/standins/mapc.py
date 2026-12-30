#!/usr/bin/env python3 -I
"""Linux `mapc` stand-in for Swift Build (4.INIX-608), backed by scripts/appletools/coredata.py (4.INIX-392: byte equal to Xcode's mapc for what it accepts).

Swift Build runs `mapc [options] MODEL.xcmappingmodel RESOURCES/MODEL.cdm` (CoreData.xcspec, com.apple.compilers.model.coredatamapping). A mapping model outside
what the oracle shows is refused with the reason as `MODEL: error: ...`, the form the xcspec's CommandOutputParser reads; nothing is written then.
A class in the current module (`.Policy`) is expanded with `--module`, and refused when `--module` is omitted.
"""
import os, plistlib, sys, xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../appletools")]
from common import die
import coredata

PLATFORMS = ("appletvos", "driverkit", "iphoneos", "macosx", "watchos", "xros", "iphonesimulator", "appletvsimulator", "watchsimulator", "xrsimulator")
VALUED = {"--sdkroot", "--module"} | {f"--{p}-deployment-target" for p in PLATFORMS}


def main(argv):
    pos, i, module = [], 0, None
    while i < len(argv):
        a = argv[i]
        if a.startswith("--module="):
            module = a.split("=", 1)[1]
        elif a == "--module":
            i += 1
            if i < len(argv):
                module = argv[i]
        elif a.split("=", 1)[0] in VALUED and "=" in a: pass
        elif a in VALUED: i += 1
        elif a == "--mapc-no-warnings": pass
        elif a.startswith("-"): die("mapc", f"unsupported option {a} (4.INIX-608 stand-in)")
        else: pos.append(a)
        i += 1
    if len(pos) != 2: die("mapc", "usage: mapc [options] MODEL.xcmappingmodel OUT.cdm (4.INIX-608 stand-in)")
    src, out = pos[0].rstrip("/"), pos[1]
    xml = os.path.join(src, "xcmapping.xml")
    try:
        data = coredata.compile_mapping_model(xml, module=module)
    except coredata.Unsupported as e:
        die(src, f"{e} (4.INIX-608 mapc stand-in)")
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, plistlib.InvalidFileException) as e:
        die(src, str(e))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as f: f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
