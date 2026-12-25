#!/usr/bin/env python3 -I
"""Linux `derq` stand-in (3.INIX-121): the one verb Swift Build runs, `derq query -f xml -i ENTITLEMENTS.plist -o OUT.der --raw`.

Swift Build asks for it for every ad hoc signed target (GeneratedFilesTaskProducer, "Generate DER entitlements"); the file is later passed to the
linker as the simulator's __ents_der section. Output is the DER form of the entitlements: [APPLICATION 16] { INTEGER 1, [CONTEXT 16] { SEQUENCE { UTF8String key, value } ... } },
keys sorted by their bytes, bool as BOOLEAN, int as INTEGER, string as UTF8String, array as SEQUENCE, dict as [CONTEXT 16] of pairs. It equals the
entitlements-DER blob rcodesign (apple-codesign 0.29.0) writes for the same plist (selftest.py compares the bytes). Data, date and real values are
refused with an explicit error: nothing is guessed.
"""
import plistlib, sys


def tlv(tag, body):
    n = len(body)
    ln = bytes([n]) if n < 0x80 else bytes([0x80 | (k := (n.bit_length() + 7) // 8)]) + n.to_bytes(k, "big")
    return bytes([tag]) + ln + body


def value(v):
    if isinstance(v, bool): return tlv(0x01, b"\xff" if v else b"\x00")
    if isinstance(v, int): return tlv(0x02, v.to_bytes((v.bit_length() + 8) // 8, "big", signed=True))
    if isinstance(v, str): return tlv(0x0C, v.encode())
    if isinstance(v, list): return tlv(0x30, b"".join(value(x) for x in v))
    if isinstance(v, dict): return dictionary(v)
    raise ValueError(f"unsupported entitlement value type {type(v).__name__}")


def dictionary(d):
    return tlv(0xB0, b"".join(tlv(0x30, tlv(0x0C, k.encode()) + value(d[k])) for k in sorted(d, key=lambda k: k.encode())))


def encode(ent):
    return tlv(0x70, tlv(0x02, b"\x01") + dictionary(ent))


def main(argv):
    if argv[:1] != ["query"] or "--raw" not in argv or "-i" not in argv or "-o" not in argv or argv[argv.index("-f") + 1:][:1] != ["xml"]:
        print("derq: unsupported request: only `query -f xml -i IN -o OUT --raw` (INIX-121 stand-in)", file=sys.stderr); return 1
    src, dst = argv[argv.index("-i") + 1], argv[argv.index("-o") + 1]
    try:
        ent = plistlib.load(open(src, "rb"))
        if not isinstance(ent, dict): raise ValueError("entitlements must be a dictionary")
        der = encode(ent)
    except (OSError, ValueError, plistlib.InvalidFileException) as e:
        print(f"derq: {src}: error: {e}", file=sys.stderr); return 1
    open(dst, "wb").write(der); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
