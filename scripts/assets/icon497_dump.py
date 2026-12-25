#!/usr/bin/env python3
"""4.INIX-497: JSON summary of an Assets.car that stays small for icon cars: icon497_dump.py CAR. Per rendition: key (hex), CSI layout, the 184 byte CSI header (hex), the TLV list
(tag, length, body hex), the payload length and SHA-256. Bitmap payloads are not printed. Python 3.9 standard library only (runs on the Mac runner)."""
import hashlib, json, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car

def summary(path):
    d = open(path, "rb").read(); b = car.Bom(d); out = []
    for k, v in b.tree("RENDITIONS"):
        c = b.block(v); tl, = struct.unpack("<I", c[168:172]); t = c[184:184 + tl]; p = 0; tlv = []
        while p < len(t):
            tag, ln = struct.unpack("<II", t[p:p + 8]); tlv.append([tag, ln, t[p + 8:p + 8 + ln].hex()]); p += 8 + ln
        pay = c[184 + tl:]
        out.append({"key": b.block(k).hex(), "layout": struct.unpack("<H", c[36:38])[0], "name": c[40:168].split(b"\0")[0].decode("latin1"), "header": c[:184].hex() if struct.unpack("<H", c[36:38])[0] not in (12, 1003, 1004) else c[:40].hex(), "tlv": tlv, "payload_len": len(pay), "payload_sha256": hashlib.sha256(pay).hexdigest(), "csi_len": len(c)})
    pc = car.parse(d)
    return {"coreui": pc["header"], "keyformat": pc["keyformat"], "facets": pc["facets"], "appearances": pc["appearances"], "renditions": out}

if __name__ == "__main__": print(json.dumps(summary(sys.argv[1]), sort_keys=True))
