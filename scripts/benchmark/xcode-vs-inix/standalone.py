"""Give the linked, freestanding ARM64 program a kernel entry for dxrun."""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "darwinuser"))
import adhocsign  # noqa: E402

LC_MAIN = 0x80000028
LC_LOAD_DYLINKER = 14
LC_UNIXTHREAD = 5
ARM_THREAD_STATE64 = 6


def make_static(path):
    """Replace the dyld entry with LC_UNIXTHREAD before ad hoc signing.

    ld64.lld always emits LC_MAIN. The benchmark links no dylibs. Its
    _start does the write and exit syscalls directly, with no Darwin root.
    Preserve section offsets, the linked instructions and all symbol data.
    """
    data = bytearray(path.read_bytes())
    layout = adhocsign.layout(data)
    if layout["cs"] or layout["cpu"] != 0x0100000C or layout["ftype"] != 2:
        raise ValueError("expected an unsigned ARM64 Mach-O executable")
    text, _ = layout["text"]
    vmaddr, _, fileoff, filesize = adhocsign.seg_fields(data, text)
    commands = []
    entry = None
    for offset, cmd, size in layout["cmds"]:
        if cmd == LC_MAIN:
            entry = struct.unpack_from("<Q", data, offset + 8)[0]
        elif cmd != LC_LOAD_DYLINKER:
            commands.append(data[offset : offset + size])
    if entry is None or not fileoff <= entry < fileoff + filesize:
        raise ValueError("no entry in __TEXT")
    # arm_thread_state64_t has 29 X registers, FP, LR, SP, PC, CPSR and flags.
    thread = bytearray(16 + 68 * 4)
    struct.pack_into("<4I", thread, 0, LC_UNIXTHREAD, len(thread), ARM_THREAD_STATE64, 68)
    struct.pack_into("<Q", thread, 16 + 32 * 8, vmaddr + entry - fileoff)
    commands.append(thread)
    table = b"".join(commands)
    end = 32 + len(table)
    if end + 16 > adhocsign.first_content(data, layout) or any(data[32 + layout["sizeofcmds"] : end + 16]):
        raise ValueError("insufficient header padding for the thread state and signature")
    struct.pack_into("<II", data, 16, len(commands), len(table))
    data[32:end] = table
    path.write_bytes(data)
