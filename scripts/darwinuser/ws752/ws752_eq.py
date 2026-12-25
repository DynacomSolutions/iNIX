#!/usr/bin/env python3
"""14.INIX-820 (W2 and W3 of 10.INIX-752): compare the Linux lane of the WindowServer stand-in with the Mac capture.

  python3 -I scripts/darwinuser/ws752/ws752_eq.py MAC_WSPROBE MAC_MSGLOG LINUX
  python3 -I scripts/darwinuser/ws752/ws752_eq.py --self-test
  python3 -I scripts/darwinuser/ws752/ws752_eq.py --self-test-join
  python3 -I scripts/darwinuser/ws752/ws752_eq.py --mask-gens MAC_WSPROBE MAC_MSGLOG LINUX

MAC_WSPROBE is docs/research/artifacts/inix-752/mac-44984664586-wsprobe.txt (the "--- wsprobe-nolog" part is read), MAC_MSGLOG is
mac-44984664586-wsprobe-msglog.txt (our own probe's Mach messages), LINUX is the file ws752_linux.sh writes:

  ===== WS752 BEGIN =====
  == arg NAME             the wsprobe argument of the run (display; display-events: the events phase is compared too, W4; display-virtual: the virtual display phases, W5;
                          display-all: both, the CI lane since 14.INIX-892)
  == wsprobe rc N          the "wsprobe:" lines of `wsprobe list` under dxrun
  == msglog rc N           the same run with msglog.dylib inserted (wsprobe: and msglog: lines); may be empty
  == wshost                the stand-in's own lines (not compared)
  ===== WS752 END =====

Compared:
  1. the lines of the phases `list`, `callback-register`, `app-only-change`, `app-only-revert`, `session-change-child`, `session-revert`,
     `origin-app`, `rollback-session`, `origin-cancel`, `events` (W4) and `session` of wsprobe, one by one (display, modes, callbacks, the event lines, session dictionary keys);
  2. when the msglog run is there: the WindowServer messages (routine ids 29000 to 34999) of those phases: direction, id, size, and the
     out-of-line sizes; and the out-of-line bytes of each reply.
Rules for what the Mac's log holds that no model can give (W3). The HID dictionary (30556) and the session dictionary (29116) are binary plists: every
byte is compared, except the bytes of the per-machine values that mask_ranges() lists (a UUID, and the IORegistry entry IDs of the HID devices).
  - the notification log (reply 30217) holds the entries of other Mac processes (the Dock moves its windows when the display changes), so its
    size is compared as empty or not empty, and its bytes are not compared;
  - threads send their messages in any order (the HID dictionary 30456 and the log 30117 come from two threads), so inside one phase the
    messages are compared as a sequence per thread group: ids 30456, 30553 and their replies are compared as a set, the rest in order.
The virtual display phases (W5, `virtual-display` and `virtual-released`) are compared only when the lane's argument is `display-virtual`: the probe lines
(the created display's ID, the online list while it exists and after its release) and the messages of com.apple.VirtualDisplay (create 1000 and its reply
1100, apply settings 2000 and its reply 2100, with the out-of-line archives of the requests: ids VIRTUAL_IDS). The Mac's virtual display is not in the online
list (session Background); the lines say so, and the Linux run must say the same.
10.INIX-899: `wsprobe virtual-join` (the lane's argument `virtual-join`) makes no change of a display before it creates the virtual display, so the display joins the online list on the Mac, as it does
in the Background and in the Aqua session (docs/research/inix-752-windowserver.md, section 10.INIX-899). Its phases are list, callback-register, virtual-display, virtual-ops (the spike's steps on the
display: its mode list is empty, an origin change on it moves nothing), virtual-released and session. The UUID of the virtual display is made anew in each Mac VM and is masked on both sides (the lines and the
record's bytes). With --mask-gens the three counters of the display record (byte 4, 12 and 16) are masked too: the Aqua session's WindowServer starts them at other values, and the run is compared with the
Aqua capture for everything else. --self-test-join runs the cases of this part (the cell darwinuser-ws752-join-selftest).
Exit 1 on any DIFF.
"""
import plistlib
import re
import struct
import sys

PHASES = ("list", "callback-register", "app-only-change", "app-only-revert", "session-change-child", "session-revert", "origin-app", "rollback-session", "origin-cancel", "virtual-display", "virtual-ops", "virtual-released", "events", "session")
VIRTUAL_PHASES = ("virtual-display", "virtual-ops", "virtual-released")
VIRTUAL_ARGS = ("display-virtual", "display-all", "virtual-join")        # the wsprobe arguments that run the virtual display phases (W5; `virtual-join`: 10.INIX-899, with the virtual-ops phase): the CI lane
VIRTUAL_IDS = (1000, 1100, 2000, 2100)     # com.apple.VirtualDisplay: create (1000, reply 1100) and apply settings (2000, reply 2100); the release sends nothing
EVENTS_ARGS = ("display-events", "display-all")          # the wsprobe arguments (the "== arg NAME" line of the lane's file) that run the events phase (W4)
UNORDERED = (30456, 30556, 30553, 30653)   # sent and answered on a thread of their own: compared as a set inside the phase
BYTES_SKIP = (30217,)                      # the notification log: the Mac run's own entries (the Dock's windows); its size is compared as empty or not
MASKED = {29116: "session", 30556: "hid"}  # binary plists: every byte is compared, except the per-machine values named in mask_ranges()
LOG_REPLY = 30217                          # the notification log: the entries of other processes make its size and bytes the Mac's own
ID_LO, ID_HI = 29000, 34999


def lane_phases(linux):
    """the phases the lane's wsprobe argument runs: all of PHASES, the events phase only for `display-events` and `display-all`, and the virtual display phases only for
    `display-virtual` and `display-all` (a file with no "== arg" line is `display`)"""
    arg = None
    for l in linux.splitlines():
        if l.startswith("== arg "):
            arg = l[7:].strip()
    return tuple(p for p in PHASES if (p != "events" or arg in EVENTS_ARGS) and (p not in VIRTUAL_PHASES or arg in VIRTUAL_ARGS))


def mask_vd_uuid(l):
    """10.INIX-899: the UUID of a virtual display is made anew for each Mac VM (the runs 45276281201 and 45276799905 differ in it and in nothing else): in a `display N` line of
    a display other than 1 it is replaced by a fixed word, on both sides"""
    m = re.match(r"^wsprobe: display (\d+) ", l)
    return re.sub(r" uuid [0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12} ", " uuid <virtual> ", l) if m and m.group(1) != "1" else l


def phase_lines(lines, phases=PHASES):
    """the `wsprobe:` lines of the named phases, each phase's own `phase NAME` line first"""
    out, cur = [], None
    for l in lines:
        if not l.startswith("wsprobe: "):
            continue
        m = re.match(r"^wsprobe: phase (\S+)$", l)
        if m:
            cur = m.group(1)
        if cur in phases:
            out.append(mask_vd_uuid(l))
    return out


def mac_wsprobe_lines(text):
    """the lines of the plain run (--- wsprobe-nolog), as the probe printed them"""
    i = text.find("--- wsprobe-nolog\n")
    j = text.find("--- wsprobe-nolog exit", i)
    return text[i:j if j >= 0 else len(text)].splitlines() if i >= 0 else []


def linux_section(text, name):
    """the lines of "== NAME ..." up to the next "== " line or the END marker"""
    out, on = [], False
    for l in text.splitlines():
        if l.startswith("== "):
            on = l[3:].split(" ")[0] == name
            continue
        if l.startswith("====="):
            on = False
            continue
        if on:
            out.append(l)
    return out


def ws_id(i, phase):
    """True for a message of the WindowServer (29000 to 34999), and in the virtual display phases for one of com.apple.VirtualDisplay (VIRTUAL_IDS)"""
    return ID_LO <= i <= ID_HI or (phase in VIRTUAL_PHASES and i in VIRTUAL_IDS)


def messages(lines, phases=PHASES):
    """[(phase, dir, id, size, [ool sizes], [ool hex])] of the WindowServer messages the msglog lines show, in order"""
    out, cur, last, cx = [], None, None, False
    for l in lines:
        m = re.match(r"^wsprobe: phase (\S+)$", l)
        if m:
            cur, last = m.group(1), None
            continue
        m = re.match(r"^msglog: (send|recv) id (\d+) bits (\S+) remote \S+ local \S+ voucher \S+ bytes (\d+):", l)
        if m:
            d, i, n = m.group(1), int(m.group(2)), int(m.group(4))
            # a line of another process or thread (the child's and the parent's lines share one file) can come between a complex WindowServer message's
            # line and its descriptor lines: a complex message that has no out-of-line descriptor yet keeps waiting for it when the other line is not a
            # WindowServer message
            # 14.INIX-892: only a plain line (no descriptors of its own) keeps it waiting. A complex line of another service (the LaunchServices check-in reply of the events
            # phase carries an out-of-line dictionary of 11 KB) owns the descriptor lines that follow it, and they must not become the WindowServer message's
            if not (last is not None and cx and not last[4] and not ws_id(i, cur) and not int(m.group(3), 16) & 0x80000000):
                last = None
            if cur in phases and ws_id(i, cur):
                last = (cur, d, i, n, [], [])
                cx = int(m.group(3), 16) & 0x80000000 != 0
                out.append(last)
            continue
        m = re.match(r"^msglog:   desc \d+ ool .* bytes (\d+):?\s*(.*)$", l)
        if m and last:
            last[4].append(int(m.group(1)))
            last[5].append(m.group(2).replace(" ", ""))
    return out


def bplist_objects(d):
    """the objects of a binary plist (the public format: "bplist00", the object table, the 32-byte trailer): a list of dicts with the type "int",
    "str", "arr", "dict" or "other", the payload span of an int, a string or an array, and the refs of an array or a dict. -> (objects, top) or None"""
    try:
        if len(d) < 40 or d[:8] != b"bplist00":
            return None
        osz, rsz = d[-26], d[-25]
        n, top, toff = struct.unpack(">QQQ", d[-24:])
        offs = [int.from_bytes(d[toff + i * osz:toff + (i + 1) * osz], "big") for i in range(n)]

        def count(o, lo):
            if lo != 15:
                return lo, o + 1
            sz = 1 << (d[o + 1] & 15)
            return int.from_bytes(d[o + 2:o + 2 + sz], "big"), o + 2 + sz

        def refs(s, c):
            return [int.from_bytes(d[s + i * rsz:s + (i + 1) * rsz], "big") for i in range(c)]

        objs = []
        ends = sorted(set(offs) | {toff})
        for o in offs:
            hi, lo = d[o] >> 4, d[o] & 15
            if hi == 1:
                objs.append({"t": "int", "span": (o + 1, o + 1 + (1 << lo))})
            elif hi == 5:
                c, s = count(o, lo)
                objs.append({"t": "str", "span": (s, s + c)})
            elif hi == 10:
                c, s = count(o, lo)
                objs.append({"t": "arr", "refs": refs(s, c)})
            elif hi == 13:
                c, s = count(o, lo)
                r = refs(s, 2 * c)
                objs.append({"t": "dict", "keys": r[:c], "vals": r[c:]})
            else:
                objs.append({"t": "other"})
            objs[-1]["raw"] = d[o:ends[ends.index(o) + 1]]
        return (objs, top) if top < len(objs) else None
    except (IndexError, struct.error):
        return None


def mask_ranges(kind, d, want_ids=False):
    """the byte ranges of the per-machine values of a dictionary reply, found by key in the binary plist (-> a sorted list, or None when it does not
    parse). Only the payload bytes of the values are masked: the markers, the lengths, the keys and the references are compared.
      "session" (29116): the value of CGSSessionUniqueSessionUUID (a string: the session's UUID, new in every login session).
      "hid" (30556): the IORegistry entry IDs, which the kernel numbers anew in every boot and on every machine (the capture runs 43583634466 and
        44984664586 differ in them and in nothing else): the integers in the arrays of the keys that end in DeviceIDs, the keys of SLDeviceDictionaries (strings, the IDs as text) and the value of IORegistryEntryID in each device's dictionary."""
    p = bplist_objects(d)
    if not p or p[0][p[1]]["t"] != "dict":
        return None
    objs, top = p
    out = []
    ids = set()

    def text(i):
        o = objs[i]
        return d[o["span"][0]:o["span"][1]].decode("ascii", "replace") if o["t"] == "str" else None

    def put(i, t):
        if objs[i]["t"] == t:
            out.append(objs[i]["span"])
            ids.add(i)

    for k, v in zip(objs[top]["keys"], objs[top]["vals"]):
        name = text(k)
        if kind == "session" and name == "CGSSessionUniqueSessionUUID":
            put(v, "str")
        elif kind == "hid" and name and name.endswith("DeviceIDs") and objs[v]["t"] == "arr":
            for r in objs[v]["refs"]:
                put(r, "int")
        elif kind == "hid" and name == "SLDeviceDictionaries" and objs[v]["t"] == "dict":
            for kk, vv in zip(objs[v]["keys"], objs[v]["vals"]):
                put(kk, "str")
                if objs[vv]["t"] == "dict":
                    for k2, v2 in zip(objs[vv]["keys"], objs[vv]["vals"]):
                        if text(k2) == "IORegistryEntryID":
                            put(v2, "int")
    if want_ids:
        return objs, top, ids
    return sorted(set(out))


def canon_tree(objs, i, ids, seen=()):
    """10.INIX-899: the plist below object I as a tree that does not depend on the order of the keys of a dictionary (the Mac's HID dictionary has its devices in another
    order in each VM: a hash order of the IDs) nor on the per-machine values (the objects in IDS): a masked object is "#", a dictionary is the sorted list of its entries"""
    o = objs[i]
    if i in ids:
        return "#"
    if o["t"] == "arr":
        return ("arr", tuple(canon_tree(objs, r, ids) for r in o["refs"]))
    if o["t"] == "dict":
        return ("dict", tuple(sorted((repr(canon_tree(objs, k, ids)), canon_tree(objs, v, ids)) for k, v in zip(o["keys"], o["vals"]))))
    return o["raw"]


def dict_equal(kind, a, b):
    """True when two dictionary replies are equal in every byte outside their masked ranges, and the ranges are the same; the HID dictionary is compared as a tree
    (canon_tree), as its device entries come in the order of the IDs' hashes"""
    if len(a) != len(b):
        return False
    if kind == "hid":
        ma, mb = mask_ranges(kind, a, True), mask_ranges(kind, b, True)
        if ma is None or mb is None:
            return False
        return canon_tree(ma[0], ma[1], ma[2]) == canon_tree(mb[0], mb[1], mb[2])
    ra, rb = mask_ranges(kind, a), mask_ranges(kind, b)
    if ra is None or ra != rb:
        return False
    x, y = bytearray(a), bytearray(b)
    for s, e in ra:
        x[s:e] = bytes(e - s)
        y[s:e] = bytes(e - s)
    return x == y


REC_FIRST = 2039     # the display record (reply 34103): the first block (the main display); each block of a virtual display that has joined the online list has 2003 bytes more
REC_VD = 2003


def mask_record(i, hx, gens):
    """10.INIX-899: the display record's bytes that are the Mac's own per VM: the UUID of the virtual display (block 2, byte 60 to 75), its word at byte 40 to 43, and, with GENS, the three counters at byte 4, 12 and 16
    (they start at 9, 9 and 3 in a fresh VM of the Background session and at other values in an Aqua session, where the WindowServer has more clients)"""
    if i != 34103 or len(hx) < 2 * REC_FIRST:
        return hx
    b = bytearray.fromhex(hx)
    if gens:
        b[4:8] = bytes(4); b[12:20] = bytes(8)
    if len(b) >= REC_FIRST + REC_VD:
        b[REC_FIRST + 40:REC_FIRST + 44] = bytes(4)    # a word that each Mac VM makes anew (0x0f7a9802, 0x0d0fc20e and 0xff6d0064 in the three captures)
        b[REC_FIRST + 60:REC_FIRST + 76] = bytes(16)
    return b.hex()


def canon(msgs, gens=False):
    """the messages in comparison order: per phase, the ordered ones as they came, then the UNORDERED ones sorted; the size of a notification
    log reply (LOG_REPLY) becomes empty (0) or not (1). Each is (phase, dir, id, size, [ool sizes], [ool hex])"""
    out, order = [], []
    for m in msgs:
        if m[0] not in order:
            order.append(m[0])
    for ph in order:
        grp = [m for m in msgs if m[0] == ph]
        fix = lambda m: (m[0], m[1], m[2], m[3], [1 if x else 0 for x in m[4]] if m[2] == LOG_REPLY else m[4], [mask_record(m[2], x, gens) for x in m[5]])
        out += [fix(m) for m in grp if m[2] not in UNORDERED]
        out += sorted((fix(m) for m in grp if m[2] in UNORDERED), key=lambda m: (m[2], m[1], m[3]))
    return out


def compare(mac_probe, mac_log, linux, gens=False):
    """-> (rows, ndiff): rows are (kind, name, text), kind EQ, DIFF or NOTE"""
    rows = []

    def add(kind, name, text=""):
        rows.append((kind, name, text))

    ph = lane_phases(linux)
    mp = phase_lines(mac_wsprobe_lines(mac_probe), ph)
    lp = phase_lines(linux_section(linux, "wsprobe"), ph)
    if not lp:
        add("DIFF", "wsprobe lines", "the Linux run printed no list or session phase line")
    for k in range(max(len(mp), len(lp))):
        a = mp[k] if k < len(mp) else None
        b = lp[k] if k < len(lp) else None
        if a == b:
            continue
        if b is None:
            add("DIFF", "missing line %d" % (k + 1), "Mac: %s" % a)
        elif a is None:
            add("DIFF", "extra line %d" % (k + 1), "Linux: %s" % b)
        else:
            add("DIFF", "line %d" % (k + 1), "Mac: %s | Linux: %s" % (a, b))
    if not any(r[0] == "DIFF" for r in rows):
        add("EQ", "wsprobe list and session lines", "%d lines" % len(mp))
    if any(p in VIRTUAL_PHASES for p in ph):   # W5: the stand-in's own account: every display it created was released (the model lost it)
        hl = linux_section(linux, "wshost")
        made = {m.group(1) for l in hl for m in [re.match(r"^wshost: virtual display (\d+) created", l)] if m}
        gone = {m.group(1) for l in hl for m in [re.match(r"^wshost: virtual display (\d+) released", l)] if m}
        if not made:
            add("DIFF", "wshost virtual display", "the stand-in logged no created virtual display")
        elif made != gone:
            add("DIFF", "wshost virtual display", "created %s, released %s: a display is still alive in the stand-in" % (sorted(made), sorted(gone)))
        else:
            add("EQ", "wshost virtual display", "%d created, all released" % len(made))

    lm = messages(linux_section(linux, "msglog"), ph)
    if not lm:
        add("NOTE", "message sequence", "no msglog run on Linux, not compared")
    else:
        mm = messages(mac_log.splitlines(), ph)
        ca, cb = canon(mm, gens), canon(lm, gens)
        a = [c[:5] for c in ca]
        b = [c[:5] for c in cb]
        bad = 0
        for k in range(max(len(a), len(b))):
            x = a[k] if k < len(a) else None
            y = b[k] if k < len(b) else None
            if x != y:
                bad += 1
                if bad <= 10:
                    add("DIFF", "message %d" % (k + 1), "Mac: %s | Linux: %s" % (x, y))
        if bad:
            add("DIFF", "message sequence", "%d of %d differ (%d messages on the Mac, %d on Linux)" % (bad, max(len(a), len(b)), len(a), len(b)))
        else:
            add("EQ", "message ids and sizes", "%d messages, ids %s" % (len(a), ",".join(str(i) for i in sorted({m[2] for m in mm if m[1] == "send"}))))
        badb = 0
        for k in range(min(len(ca), len(cb))):
            if ca[k][2] in MASKED:
                same = len(ca[k][5]) == len(cb[k][5]) and all(dict_equal(MASKED[ca[k][2]], bytes.fromhex(x), bytes.fromhex(y)) for x, y in zip(ca[k][5], cb[k][5]))
            else:
                same = ca[k][2] in BYTES_SKIP or ca[k][5] == cb[k][5]
            if not same:
                badb += 1
                if badb <= 5:
                    add("DIFF", "out-of-line bytes of message %d (id %d)" % (k + 1, ca[k][2]), "differ")
        if not badb and len(ca) == len(cb):
            add("EQ", "out-of-line bytes", "%d replies carry data" % sum(1 for m in ca if any(m[5]) and m[2] not in BYTES_SKIP))
    return rows, sum(1 for r in rows if r[0] == "DIFF")


def report(rows):
    for kind, name, text in rows:
        print("%-5s %s%s" % (kind, name, (": " + text) if text else ""))


def main(argv):
    if len(argv) == 2 and argv[1] == "--self-test":
        return self_test()
    if len(argv) == 2 and argv[1] == "--self-test-join":
        return self_test_join()
    gens = len(argv) == 5 and argv[1] == "--mask-gens"
    if len(argv) != 4 and not gens:
        print(__doc__)
        return 2
    mp, ml, lx = (open(p, errors="replace").read() for p in argv[2 if gens else 1:])
    rows, nd = compare(mp, ml, lx, gens)
    report(rows)
    eq = sum(1 for r in rows if r[0] == "EQ")
    print("%d EQ, %d DIFF" % (eq, nd))
    return 1 if nd else 0


# ---- self-test: pure Python, fake inputs ----

def snd(i, n):
    return "msglog: send id %d bits 0x131513 remote 0x1 local 0x2 voucher 0x3 bytes %d: 13151300" % (i, n)


def rcv(i, n, ool=None, fill="01"):
    out = ["msglog: recv id %d bits 0x80001200 remote 0x0 local 0x2 voucher 0x0 bytes %d: 00120080" % (i, n)]
    if ool is not None:
        out.append("msglog:   desc 0 ool type 1 copy 1 dealloc 1 addr 0x10 bytes %d:%s" % (ool, (" " + fill * ool) if ool else ""))
    return out


def rcvx(i, data):
    """a reply with one out-of-line area that holds DATA (bytes)"""
    return ["msglog: recv id %d bits 0x80001200 remote 0x0 local 0x2 voucher 0x0 bytes 56: 00120080" % i,
            "msglog:   desc 0 ool type 1 copy 1 dealloc 1 addr 0x10 bytes %d: %s" % (len(data), data.hex())]


def fake_hid(kbd=4294968170, mouse=3070845110976512, product="Keyboard"):
    """a HID dictionary as a binary plist: the device IDs are the per-machine values"""
    dev = lambda i, p: {"IORegistryEntryID": i, "Product": p, "VendorID": 1452}
    return plistlib.dumps({"SLKeyboardDeviceIDs": [kbd], "SLMouseDeviceIDs": [kbd, mouse], "SLDefaultKeyboardID": 198,
                           "SLDeviceDictionaries": {str(kbd): dev(kbd, product), str(mouse): dev(mouse, "Mouse")}}, fmt=plistlib.FMT_BINARY)


def fake_session(uuid="1A77FC81-8BB4-4169-B7FE-F1BA682641B1", user="runner"):
    return plistlib.dumps({"CGSSessionUniqueSessionUUID": uuid, "kCGSSessionUserNameKey": user, "kCGSSessionUserIDKey": 501}, fmt=plistlib.FMT_BINARY)


def log(*parts):
    """a msglog run: parts are ("phase", name) or lists of lines"""
    out = []
    for p in parts:
        if isinstance(p, tuple):
            out.append("wsprobe: phase %s" % p[1])
        else:
            out += p
    return "\n".join(out) + "\n"


def change(order=0, log_size=940, ack_fill="01", hid=None):
    """the messages of one transaction: the HID dictionary and its neighbours come in either order (two threads)"""
    hid = hid or fake_hid()
    a = [snd(30553, 24), snd(30456, 24)] + rcv(30653, 40) + rcvx(30556, hid)
    if order:
        a = [snd(30456, 24), snd(30553, 24)] + rcvx(30556, hid) + rcv(30653, 40)
    return a + [snd(30117, 24)] + rcv(30217, 56, log_size, ack_fill) + [snd(33009, 68)] + rcv(33109, 40)


def events(skip=None, size=36, extra=None):
    """the messages of the events phase (W4): the connection (29000 on the service port), the 32039 reply with two ports, and the routines of the event source"""
    seq = [(29000, 24, 60), (32039, 36, 64), (30119, 48, 36)] + [(30379, 40 + 4 * k, 36) for k in range(6)] + [(30272, 36, 40), (30270, 36, 40), (30283, size, 36)]
    out = []
    for i, n, r in seq:
        if i != skip:
            out += [snd(i, n)] + rcv(i + 100, r)
    return out + (extra or [])


MAC_PROBE = """wsprobe: phase list
wsprobe: main 1 online err 0 count 1 active err 0 count 1
wsprobe: display 1 bounds 0,0 1920x1200
wsprobe: phase callback-register
wsprobe: register err 0
wsprobe: phase app-only-change
wsprobe: begin err 0
wsprobe: callback display 1 flags 0x1
wsprobe: callback display 1 flags 0x1008
wsprobe: complete option 0 err 0
wsprobe: callbacks 2
wsprobe: phase origin-app
wsprobe: begin err 0
wsprobe: configure origin err 0
wsprobe: complete option 0 err 0
wsprobe: callbacks 0
wsprobe: phase virtual-display
wsprobe: classes 1 1 1 1
wsprobe: phase events
wsprobe: source 1
wsprobe: key keycode 1 flags 0x100000 unicode len 1 first 0x73
wsprobe: event type 12 flags 0x80000
wsprobe: phase session
wsprobe: session dictionary A,B
wsprobe: phase end"""
FAKE_MAC = "=== WS752 RUN\n--- wsprobe-nolog\n%s\n--- wsprobe-nolog exit 0\n" % MAC_PROBE
FAKE_MAC_LOG = log(("phase", "list"), [snd(29010, 24)] + rcv(29110, 40) + [snd(34003, 40)] + rcv(34103, 56, 4), ("phase", "app-only-change"), change(0, 940),
                   ("phase", "origin-app"), [snd(30117, 24)] + rcv(30217, 56, 0) + [snd(33009, 68)] + rcv(33109, 40),
                   ("phase", "virtual-display"), [snd(30900, 24), snd(34003, 40)], ("phase", "events"), events(), ("phase", "session"), [snd(29016, 44)] + rcvx(29116, fake_session()), ("phase", "end"))


VD_PROBE = """wsprobe: phase virtual-display
wsprobe: classes 1 1 1 1
wsprobe: virtual created 1 applied 1 id 3
wsprobe: main 1 online err 0 count 1 active err 0 count 1
wsprobe: online[0] 1
wsprobe: display 3 bounds 0,0 0x0 rotation 0 main -1 builtin -1 active -1 asleep -1 online -1 mirrors 4294967295 vendor 0xffffffff model 0xffffffff serial 0xffffffff unit 4294967295 uuid - ioport 0
wsprobe: modes -1 with-duplicates -1
wsprobe: phase virtual-released
wsprobe: main 1 online err 0 count 1 active err 0 count 1
wsprobe: online[0] 1
"""


def sndx(i, n, data):
    """a request with one out-of-line area that holds DATA (bytes) and a port descriptor"""
    return ["msglog: send id %d bits 0x80131513 remote 0x1 local 0x2 voucher 0x3 bytes %d: 13151380" % (i, n),
            "msglog:   desc 0 ool type 1 copy 1 dealloc 0 addr 0x10 bytes %d: %s" % (len(data), data.hex()),
            "msglog:   desc 1 port 0x3703 disposition 17"]


def vd_msgs(skip=None, rsize=52, args=b"archive-A", extra=None, other=()):
    """the messages of com.apple.VirtualDisplay in the virtual-display phase: create (1000, 1100) and apply settings (2000, 2100)"""
    out = []
    if skip != 1000:
        out += [snd(1026, 76)] + sndx(1000, 68, b"descriptor-archive") + rcv(1100, rsize)
    if skip != 2000:
        out += sndx(2000, 56, args) + rcv(2100, 36)
    return out + list(other) + (extra or [])


def with_vd(base, old, probe_old, vd, probe=VD_PROBE):
    """BASE (a fixture log) with its virtual-display phase's messages OLD swapped for the lines VD, and a virtual-released phase after them"""
    return base.replace("wsprobe: phase virtual-display\n%s\n" % old, "wsprobe: phase virtual-display\n%s\nwsprobe: phase virtual-released\n" % "\n".join(vd))


VD_HOST = "wshost: virtual display 2 created (descriptor 1111 bytes)\nwshost: virtual display 3 created (descriptor 1111 bytes)\nwshost: virtual display 2 released\nwshost: virtual display 3 released"


def fake_linux(probe, lg, arg="display-events", host=None):
    if host is None:
        host = VD_HOST if arg in VIRTUAL_ARGS else "wshost: x"
    return "===== WS752 BEGIN =====\n== arg %s\n== wsprobe rc 0\n%s\n== msglog rc 0\n%s\n== wshost\n%s\n===== WS752 END =====\n" % (arg, probe, lg, host)


def lin_log(order=1, log_size=912, ack_fill="02", extra=None, drop=None, origin_extra=None, hid=None, ses=None, ev=None):
    ch = change(order, log_size, ack_fill, hid)
    if drop:
        ch = [l for l in ch if not l.startswith("msglog: send id %d " % drop)]
    return log(("phase", "list"), [snd(29010, 24)] + rcv(29110, 40) + [snd(34003, 40)] + rcv(34103, 56, 4), ("phase", "app-only-change"), ch + (extra or []),
               ("phase", "origin-app"), [snd(30117, 24)] + rcv(30217, 56, 0) + [snd(33009, 68)] + rcv(33109, 40) + (origin_extra or []),
               ("phase", "virtual-display"), [snd(30901, 24)], ("phase", "events"), events() if ev is None else ev, ("phase", "session"), [snd(29016, 44)] + rcvx(29116, ses or fake_session()), ("phase", "end"))


GOOD_PROBE = MAC_PROBE.replace("wsprobe: classes 1 1 1 1", "wsprobe: classes 0 0 0 0")


def self_test():
    bad = []

    def check(name, cond):
        print("%s %s" % ("ok  " if cond else "FAIL", name))
        if not cond:
            bad.append(name)

    def run(probe=GOOD_PROBE, lg=None):
        return compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(probe, lin_log() if lg is None else lg))

    # 1. equal: lines and messages equal; the thread order of 30456 and 30553, the size of the notification log and its bytes may differ; a later phase is not compared
    rows, nd = run()
    check("equal inputs: no DIFF", nd == 0)
    check("equal inputs: EQ rows for lines, messages and bytes", [r[1] for r in rows if r[0] == "EQ"] == ["wsprobe list and session lines", "message ids and sizes", "out-of-line bytes"])
    # 2. a differing line, a missing line, an extra line
    rows, nd = run(GOOD_PROBE.replace("1920x1200", "1280x800"))
    check("a differing line is a DIFF", nd == 1 and rows[0][0] == "DIFF" and "1280x800" in rows[0][2] and "1920x1200" in rows[0][2])
    rows, nd = run(GOOD_PROBE.replace("wsprobe: display 1 bounds 0,0 1920x1200\n", ""))
    check("a missing line is a DIFF", nd >= 1 and any(r[0] == "DIFF" and r[1].startswith(("missing line", "line ")) for r in rows))
    rows, nd = run(GOOD_PROBE.replace("wsprobe: phase end", "wsprobe: session extra\nwsprobe: phase end"))
    check("an extra line is a DIFF", any(r[0] == "DIFF" and r[1].startswith("extra line") for r in rows))
    # 3. the callbacks (W3): a missing, a wrong and a repeated callback, the callback count
    rows, nd = run(GOOD_PROBE.replace("wsprobe: callback display 1 flags 0x1008\n", ""))
    check("a missing callback is a DIFF", nd >= 1 and any("0x1008" in r[2] for r in rows if r[0] == "DIFF"))
    rows, nd = run(GOOD_PROBE.replace("flags 0x1008", "flags 0x1000"))
    check("a wrong callback flag is a DIFF", nd >= 1)
    rows, nd = run(GOOD_PROBE.replace("callbacks 2", "callbacks 0"))
    check("a wrong callback count is a DIFF", nd >= 1)
    # 4. a probe that printed nothing (the base: no WindowServer, no list phase)
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux("", ""))
    check("no probe lines is a DIFF", nd >= 1 and rows[0][1] == "wsprobe lines")
    # 5. message sequence: a reply size, a request id, a missing transaction request, the 33009 reply
    rows, nd = run(lg=lin_log().replace("bytes 40: 00120080", "bytes 44: 00120080", 1))
    check("a differing reply size is a DIFF", any(r[0] == "DIFF" and r[1].startswith("message") for r in rows))
    rows, nd = run(lg=lin_log().replace("send id 33009", "send id 33010"))
    check("a differing request id is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(drop=33009))
    check("a missing 33009 request is a DIFF", nd >= 1 and any(r[0] == "DIFF" and "33009" in r[2] for r in rows))
    rows, nd = run(lg=lin_log(extra=[snd(30213, 36)]))
    check("an extra request is a DIFF", nd >= 1)
    # 6. the notification log reply: not empty is the same, empty is not; its bytes are not compared
    rows, nd = run(lg=lin_log(log_size=0))
    check("an empty notification log is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(log_size=940, ack_fill="ff"))
    check("the notification log's bytes and size are not compared", nd == 0)
    # 7. the HID dictionary is out-of-line data that is compared, and the threads' order is not
    rows, nd = run(lg=lin_log(order=0, log_size=940).replace("bytes 4: 01010101", "bytes 4: 02020202"))
    check("differing out-of-line bytes are a DIFF", any(r[0] == "DIFF" and r[1].startswith("out-of-line") for r in rows))
    # 7a. the dictionaries (W3): every byte but the per-machine values is compared
    rows, nd = run(lg=lin_log(hid=fake_hid(kbd=4294968139, mouse=3252738553020416), ses=fake_session(uuid="189A3208-14B9-420D-B57C-21512713092C")))
    check("other device IDs and another UUID are not a DIFF", nd == 0)
    rows, nd = run(lg=lin_log(hid=fake_hid(product="Keyboarc")))
    check("a changed byte of a HID dictionary string is a DIFF", any(r[0] == "DIFF" and "30556" in r[1] for r in rows))
    rows, nd = run(lg=lin_log(ses=fake_session(user="runnes")))
    check("a changed byte of the session dictionary is a DIFF", any(r[0] == "DIFF" and "29116" in r[1] for r in rows))
    h = bytearray(fake_hid()); h[-1] ^= 1   # the trailer
    rows, nd = run(lg=lin_log(hid=bytes(h)))
    check("a changed trailer byte is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(hid=b"not a plist" * 4))
    check("a dictionary that is no plist is a DIFF", nd >= 1)
    h = fake_hid(); u = fake_session()
    check("the masks are only the values: the UUID (36 bytes), and the two device IDs (8 bytes each, shared by their lists) and their two key strings (10 and 16 bytes)",
          sum(e - s for s, e in mask_ranges("session", u)) == 36 and sorted(e - s for s, e in mask_ranges("hid", h)) == [8, 8, 10, 16])
    rows, nd = run(lg=lin_log(order=0))
    check("the order of the two threads' messages is not compared", nd == 0)
    # 7b. the origin phases (W3): a no-op transaction has no callback and no notification log entry
    rows, nd = run(GOOD_PROBE.replace("wsprobe: complete option 0 err 0\nwsprobe: callbacks 0", "wsprobe: complete option 0 err 0\nwsprobe: callbacks 2"))
    check("callbacks after a no-op origin transaction are a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(origin_extra=[snd(34003, 40)] + rcv(34103, 56, 4)))
    check("an extra display read in the origin phase is a DIFF", nd >= 1)
    # 7c. another process's line between a complex reply and its out-of-line descriptor (the child and the parent write one file)
    lg = lin_log().replace("msglog:   desc 0 ool type 1 copy 1 dealloc 1 addr 0x10 bytes 4:", snd(78, 24) + "\nmsglog:   desc 0 ool type 1 copy 1 dealloc 1 addr 0x10 bytes 4:", 1)
    rows, nd = run(lg=lg)
    check("a foreign line before the out-of-line descriptor is not a DIFF", nd == 0 and lg != lin_log())
    # 7d. (14.INIX-892) a complex message of another service with an out-of-line area of its own (the LaunchServices check-in reply) after a WindowServer reply that has none:
    # the area is the other message's, and is not attached to the WindowServer reply
    foreign = ["msglog: recv id 536870912 bits 0x80001200 remote 0x0 local 0x2 voucher 0x0 bytes 116: 00120080",
               "msglog:   desc 0 ool type 1 copy 1 dealloc 0 addr 0x10 bytes 11763: 00000006 000000d4"]
    lg = lin_log().replace(rcv(29100, 60)[0], rcv(29100, 60)[0] + "\n" + "\n".join(foreign), 1)
    rows, nd = run(lg=lg)
    check("an out-of-line area of another service's complex message is not attached to a WindowServer reply", nd == 0 and lg != lin_log())
    # 8. no msglog run: lines only, the sequence is a NOTE
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(GOOD_PROBE, ""))
    check("no msglog run: a NOTE, no DIFF", nd == 0 and any(r[0] == "NOTE" for r in rows))
    # 9. phases outside the list are not compared (the virtual display)
    rows, nd = run(GOOD_PROBE.replace("wsprobe: phase end", "wsprobe: phase virtual-released\nwsprobe: other"))
    check("a later phase is not compared", nd == 0)
    # 10. the events phase (W4): the probe lines and the WindowServer messages are compared
    rows, nd = run()
    check("the events routines are in the compared messages", any(r[0] == "EQ" and r[1] == "message ids and sizes" and all(str(i) in r[2] for i in (32039, 30119, 30379, 30283)) for r in rows))
    rows, nd = run(GOOD_PROBE.replace("keycode 1 flags 0x100000", "keycode 2 flags 0x100000"))
    check("a differing keycode in the events phase is a DIFF", nd >= 1 and any("keycode 2" in r[2] for r in rows if r[0] == "DIFF"))
    rows, nd = run(GOOD_PROBE.replace("event type 12 flags 0x80000", "event type 12 flags 0x0"))
    check("a differing flags value in the events phase is a DIFF", nd >= 1)
    rows, nd = run(GOOD_PROBE.replace("wsprobe: event type 12 flags 0x80000\n", ""))
    check("a missing events line is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(ev=events(skip=30119)))
    check("a missing 30119 exchange in the events phase is a DIFF", nd >= 1 and any(r[0] == "DIFF" and "30119" in r[2] for r in rows))
    rows, nd = run(lg=lin_log(ev=events(size=88)))
    check("a differing 30283 request size is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(ev=events(extra=[snd(30119, 48)])))
    check("an extra request in the events phase is a DIFF", nd >= 1)
    rows, nd = run(lg=lin_log(ev=events(skip=29000)))
    check("a missing connection request in the events phase is a DIFF", nd >= 1)
    # 11. the lane's argument chooses the phases: `display` (no events) compares no events phase, a file with no "== arg" line is `display`
    noev_probe = GOOD_PROBE.replace("wsprobe: phase events\nwsprobe: source 1\nwsprobe: key keycode 1 flags 0x100000 unicode len 1 first 0x73\nwsprobe: event type 12 flags 0x80000\n", "")
    noev_log = lin_log(ev=[])
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(noev_probe, noev_log, "display"))
    check("arg display: a run without the events phase is not a DIFF", nd == 0 and noev_probe != GOOD_PROBE)
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(noev_probe, noev_log, "display").replace("== arg display\n", ""))
    check("no arg line is display: no events phase is not a DIFF", nd == 0)
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(noev_probe, noev_log, "display-events"))
    check("arg display-events: a run without the events phase is a DIFF", nd >= 1)
    rows, nd = compare(FAKE_MAC, FAKE_MAC_LOG, fake_linux(GOOD_PROBE, lin_log(), "display"))
    check("arg display: the events phase of a run is not compared, and lane_phases follows the argument", nd == 0 and lane_phases(fake_linux("", "", "display")) == tuple(p for p in PHASES if p != "events" and p not in VIRTUAL_PHASES)
          and lane_phases(fake_linux("", "", "display-events")) == tuple(p for p in PHASES if p not in VIRTUAL_PHASES))
    # 12. the virtual display phases (W5): compared only for the lane argument `display-virtual`
    vmac = FAKE_MAC.replace("wsprobe: phase virtual-display\nwsprobe: classes 1 1 1 1\n", VD_PROBE)
    vmaclog = with_vd(FAKE_MAC_LOG, snd(30900, 24) + "\n" + snd(34003, 40), None, vd_msgs(None))
    check("the fixtures hold the virtual phases", "phase virtual-released" in vmac and "send id 1000" in vmaclog and "send id 30900" not in vmaclog)

    def vrun(probe=None, vd=None, arg="display-virtual", host=None):
        pr = GOOD_PROBE.replace("wsprobe: phase virtual-display\nwsprobe: classes 0 0 0 0\n", VD_PROBE) if probe is None else probe
        lg = with_vd(lin_log(), snd(30901, 24), None, vd_msgs(None) if vd is None else vd)
        return compare(vmac, vmaclog, fake_linux(pr, lg, arg, host))

    rows, nd = vrun()
    check("virtual: equal inputs, no DIFF, and the messages 1000, 1100, 2000 and 2100 are compared", nd == 0 and any(r[0] == "EQ" and r[1] == "message ids and sizes" and all(str(i) in r[2] for i in (1000, 2000)) for r in rows))
    check("virtual: the out-of-line archives count as data", any(r[0] == "EQ" and r[1] == "out-of-line bytes" for r in rows))
    rows, nd = vrun(vd=vd_msgs(skip=1000))
    check("virtual: a missing create (1000) is a DIFF", nd >= 1 and any(r[0] == "DIFF" and "1000" in r[2] for r in rows))
    rows, nd = vrun(vd=vd_msgs(skip=2000))
    check("virtual: a missing apply settings (2000) is a DIFF", nd >= 1 and any(r[0] == "DIFF" and "2000" in r[2] for r in rows))
    rows, nd = vrun(vd=vd_msgs(rsize=56))
    check("virtual: a differing reply (1100 size) is a DIFF", nd >= 1 and any(r[0] == "DIFF" and "1100" in r[2] for r in rows))
    rows, nd = vrun(vd=vd_msgs(args=b"archive-B"))
    check("virtual: a differing out-of-line archive of the request is a DIFF", any(r[0] == "DIFF" and r[1].startswith("out-of-line") for r in rows))
    rows, nd = vrun(vd=vd_msgs(extra=sndx(2000, 56, b"archive-A") + rcv(2100, 36)))
    check("virtual: an extra request is a DIFF", nd >= 1)
    rows, nd = vrun(vd=vd_msgs(extra=sndx(1000, 68, b"descriptor-archive") + rcv(1100, 52)))
    check("virtual: a second create is a DIFF", nd >= 1)
    rows, nd = vrun(vd=vd_msgs(other=[snd(34003, 40)] + rcv(34103, 56, 4)))
    check("virtual: an extra display read is a DIFF", nd >= 1)
    rows, nd = vrun(vd=vd_msgs(other=[snd(1018, 36), snd(1026, 76)] + rcv(1118, 56)))
    check("virtual: messages of other services (look-ups, analytics) are not compared", nd == 0)
    still = VD_PROBE.replace("wsprobe: phase virtual-released\nwsprobe: main 1 online err 0 count 1 active err 0 count 1\nwsprobe: online[0] 1\n",
                             "wsprobe: phase virtual-released\nwsprobe: main 1 online err 0 count 2 active err 0 count 2\nwsprobe: online[0] 1\nwsprobe: online[1] 3\n")
    rows, nd = vrun(probe=GOOD_PROBE.replace("wsprobe: phase virtual-display\nwsprobe: classes 0 0 0 0\n", still))
    check("virtual: a display that is still listed after the release is a DIFF", still != VD_PROBE and nd >= 1 and any(r[0] == "DIFF" for r in rows))
    joined = VD_PROBE.replace("wsprobe: main 1 online err 0 count 1 active err 0 count 1\nwsprobe: online[0] 1\nwsprobe: display 3", "wsprobe: main 1 online err 0 count 2 active err 0 count 2\nwsprobe: online[0] 1\nwsprobe: online[1] 3\nwsprobe: display 3", 1)
    rows, nd = vrun(probe=GOOD_PROBE.replace("wsprobe: phase virtual-display\nwsprobe: classes 0 0 0 0\n", joined))
    check("virtual: a display that joins the online list while it exists is a DIFF (the Mac's does not, session Background)", joined != VD_PROBE and nd >= 1)
    rows, nd = vrun(probe=GOOD_PROBE.replace("wsprobe: phase virtual-display\nwsprobe: classes 0 0 0 0\n", VD_PROBE.replace("applied 1 id 3", "applied 0 id 3")))
    check("virtual: a failed apply is a DIFF", nd >= 1)
    rows, nd = vrun(probe=GOOD_PROBE.replace("wsprobe: phase virtual-display\nwsprobe: classes 0 0 0 0\n", VD_PROBE.replace("id 3", "id 4")))
    check("virtual: another display ID is a DIFF", nd >= 1)
    rows, nd = vrun(probe=GOOD_PROBE)
    check("virtual: a run with no virtual phase lines is a DIFF", nd >= 1)
    rows, nd = vrun(host=VD_HOST.replace("wshost: virtual display 3 released", ""))
    check("virtual: a display the stand-in did not release (still in its model) is a DIFF", nd == 1 and any(r[0] == "DIFF" and r[1] == "wshost virtual display" and "3" in r[2] for r in rows))
    rows, nd = vrun(host="wshost: x")
    check("virtual: a stand-in that logged no created display is a DIFF", nd >= 1 and any(r[1] == "wshost virtual display" for r in rows))
    rows, nd = vrun(arg="display")
    check("arg display: the virtual phases of the Mac and of the run are not compared", nd == 0)
    check("lane_phases: the virtual phases are only for display-virtual", lane_phases(fake_linux("", "", "display-virtual")) == tuple(p for p in PHASES if p != "events")
          and not set(VIRTUAL_PHASES) & set(lane_phases(fake_linux("", "", "display"))) and not set(VIRTUAL_PHASES) & set(lane_phases(fake_linux("", "", "display-events"))))
    check("lane_phases: display-all runs every phase", lane_phases(fake_linux("", "", "display-all")) == PHASES)
    print("self-test: %s" % ("FAIL (%d)" % len(bad) if bad else "ok"))
    return 1 if bad else 0


# ---- self-test of the join part (10.INIX-899, the cell darwinuser-ws752-join-selftest): the real Mac captures, and the plists made here ----

def self_test_join():
    import os
    bad = []

    def check(name, cond):
        print("%s %s" % ("ok  " if cond else "FAIL", name))
        if not cond:
            bad.append(name)

    art = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "docs", "research", "artifacts", "inix-752")
    with open(os.path.join(art, "mac-45276799905-join-wsprobe.txt"), errors="replace") as f:
        mp = f.read()
    with open(os.path.join(art, "mac-45276799905-join-msglog.txt"), errors="replace") as f:
        ml = f.read()
    with open(os.path.join(art, "mac-45276270516-join-aqua-wsprobe.txt"), errors="replace") as f:
        ap = f.read()
    with open(os.path.join(art, "mac-45276270516-join-aqua-msglog.txt"), errors="replace") as f:
        al = f.read()

    def as_linux(probe, log, host="wshost: virtual display 2 created (descriptor 1111 bytes)\nwshost: virtual display 2 released"):
        pl = [l for l in mac_wsprobe_lines(probe) if l.startswith("wsprobe: ")]
        gl = [l for l in log.splitlines() if l.startswith(("wsprobe: ", "msglog: "))]
        return "===== WS752 BEGIN =====\n== arg virtual-join\n== wsprobe rc 0\n%s\n== msglog rc 0\n%s\n== wshost\n%s\n===== WS752 END =====\n" % ("\n".join(pl), "\n".join(gl), host)

    base = as_linux(mp, ml)
    rows, nd = compare(mp, ml, base)
    check("the Background capture against itself: no DIFF, four EQ rows", nd == 0 and sum(1 for r in rows if r[0] == "EQ") == 4)
    rows, nd = compare(ap, al, as_linux(ap, al), True)
    check("the Aqua capture against itself, counters masked: no DIFF", nd == 0)
    rows, nd = compare(ap, al, base, True)
    check("the Aqua capture against the Background capture: only the masked words differ, no DIFF", nd == 0)
    rows, nd = compare(mp, ml, base.replace("wsprobe: main 1 online err 0 count 2 active err 0 count 2", "wsprobe: main 1 online err 0 count 1 active err 0 count 1"))
    check("a virtual display that does not join the online list is a DIFF", nd >= 1)
    rel = base.replace("wsprobe: phase virtual-released\nwsprobe: main 1 online err 0 count 1 active err 0 count 1\nwsprobe: online[0] 1", "wsprobe: phase virtual-released\nwsprobe: main 1 online err 0 count 2 active err 0 count 2\nwsprobe: online[0] 1\nwsprobe: online[1] 3")
    rows, nd = compare(mp, ml, rel)
    check("a display that stays after its release is a DIFF", rel != base and nd >= 1)
    rows, nd = compare(mp, ml, base.replace("virtual display 2 released", "virtual display 2 kept"))
    check("a display that the stand-in never released is a DIFF", nd >= 1)
    # the display record: the UUID and the per-VM word are masked, every other byte is compared
    rec = [m for m in messages(ml.splitlines(), PHASES) if m[2] == 34103 and m[4] and m[4][0] == 4042][0][5][0]
    flip = lambda hx, at: hx[:2 * at] + ("%02x" % (int(hx[2 * at:2 * at + 2], 16) ^ 255)) + hx[2 * at + 2:]
    check("the record: the UUID of the virtual display is masked", mask_record(34103, flip(rec, REC_FIRST + 60), False) == mask_record(34103, rec, False))
    check("the record: the per-VM word at byte 40 of block 2 is masked", mask_record(34103, flip(rec, REC_FIRST + 41), False) == mask_record(34103, rec, False))
    check("the record: the mode count of block 2 is compared", mask_record(34103, flip(rec, REC_FIRST + 100), False) != mask_record(34103, rec, False))
    check("the record: the main display's block is compared", mask_record(34103, flip(rec, 100), False) != mask_record(34103, rec, False))
    check("the record: the counters are compared unless masked", mask_record(34103, flip(rec, 4), False) != mask_record(34103, rec, False) and mask_record(34103, flip(rec, 4), True) == mask_record(34103, rec, True))
    check("the record: another reply is not touched", mask_record(30117, rec, True) == rec)
    # the HID dictionary: the devices come in another order in each Mac VM and carry other IDs, and nothing else may differ
    def hid(order, ids, flag=True):
        dev = {"IORegistryEntryID": 0, "Product": "Keyboard", "Active": flag}
        devs = {}
        for n in order:
            devs[str(ids[n])] = dict(dev, IORegistryEntryID=ids[n], Product="Device %d" % n)
        return plistlib.dumps({"SLDeviceDictionaries": devs, "KeyboardDeviceIDs": [ids[n] for n in order], "Count": len(order)}, fmt=plistlib.FMT_BINARY)

    a = hid([0, 1, 2], [4294968134, 4294968139, 4294968150])
    check("the HID dictionary parses", mask_ranges("hid", a) is not None and len(mask_ranges("hid", a)) > 0)
    check("the HID dictionary: the same devices with other IDs in another order are equal", dict_equal("hid", a, hid([2, 0, 1], [4294968167, 4294968162, 4294968190])))
    check("the HID dictionary: the same bytes are equal", dict_equal("hid", a, a))
    check("the HID dictionary: another value of a device is not equal", not dict_equal("hid", a, hid([2, 0, 1], [4294968167, 4294968162, 4294968190], False)))
    check("the HID dictionary: a missing device is not equal", not dict_equal("hid", a, hid([0, 1], [4294968134, 4294968139, 4294968150])))
    check("the session dictionary is still compared in byte order", not dict_equal("session", plistlib.dumps({"CGSSessionUniqueSessionUUID": "AAAA", "k": 1}, fmt=plistlib.FMT_BINARY), plistlib.dumps({"CGSSessionUniqueSessionUUID": "AAAA", "k": 2}, fmt=plistlib.FMT_BINARY)))
    print("self-test-join: %s" % ("FAILED: " + ", ".join(bad) if bad else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
