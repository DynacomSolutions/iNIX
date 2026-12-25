#!/usr/bin/env python3
"""Produce, on Linux, the Virtualization.framework VM identity pieces that are plain data (INIX-048).

  python3 -I vmidentity.py hwmodel BuildManifest.plist OUT.bin   # VZMacHardwareModel.dataRepresentation
  python3 -I vmidentity.py ecid OUT.bin                          # VZMacMachineIdentifier.dataRepresentation (random ECID)
  python3 -I vmidentity.py disk OUT.img SIZE_GB                  # blank sparse raw disk (tart "diskFormat":"raw")
  python3 -I vmidentity.py selftest
Not produced here: auxiliary storage. Its content is written by the installer (iBoot plus Apple-personalised images), see the INIX-048 doc.
"""
import base64, plistlib, secrets, sys

# Byte-exact copy of a hardwareModel from a public Cirrus Labs tart image (config.json, VirtualMac2,1), used only to check the encoder.
CIRRUS_HWMODEL = ("YnBsaXN0MDDTAQIDBAQFXxAZRGF0YVJlcHJlc2VudGF0aW9uVmVyc2lvbl8QD1BsYXRmb3JtVmVyc2lvbl8QEk1pbmltdW1TdXBwb3J0ZWRPUxACowYHBxANEAAIDys9UlRYWgAAAAAAAAEBAAAAAAAAAAgAAAAAAAAAAAAAAAAAAABc")

def hwmodel(min_host_os):
    # shortcut: DataRepresentationVersion 2 and PlatformVersion 2 are copied from a Cirrus image, not derived from Apple documentation; recheck when VirtualMac3 appears.
    return plistlib.dumps({"DataRepresentationVersion": 2, "PlatformVersion": 2, "MinimumSupportedOS": list(min_host_os)}, fmt=plistlib.FMT_BINARY, sort_keys=False)

# Apple writes the ECID as a 16-byte big-endian integer object, which plistlib would shorten; so patch a template instead.
CIRRUS_ECID = base64.b64decode("YnBsaXN0MDDRAQJURUNJRBQAAAAAAAAAAPV1i7BDhWpaCAsQAAAAAAAAAQEAAAAAAAAAAwAAAAAAAAAAAAAAAAAAACE=")

def ecid(value=None):
    v = secrets.randbits(64) if value is None else value
    return CIRRUS_ECID[:17] + v.to_bytes(16, "big") + CIRRUS_ECID[33:]

def disk(path, gb):
    with open(path, "xb") as f: f.truncate(gb << 30)

def selftest():
    assert hwmodel((13, 0, 0)) == base64.b64decode(CIRRUS_HWMODEL), "hardware model differs from Virtualization.framework output"
    assert ecid(17687196700730813018) == CIRRUS_ECID and plistlib.loads(ecid(1)) == {"ECID": 1} and len(ecid(1)) == 68
    print("selftest ok")

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: selftest()
    elif a[:1] == ["hwmodel"]:
        m = plistlib.load(open(a[1], "rb")); v = m["BuildIdentities"][0]["Info"]
        mins = {b["Info"]["VirtualMachineMinHostOS"] for b in m["BuildIdentities"] if "VirtualMachineMinHostOS" in b["Info"]}
        assert len(mins) == 1, mins
        open(a[2], "wb").write(hwmodel(tuple(int(x) for x in mins.pop().split("."))))
    elif a[:1] == ["ecid"]: open(a[1], "wb").write(ecid())
    elif a[:1] == ["disk"]: disk(a[1], int(a[2]))
    else: raise SystemExit(__doc__)
