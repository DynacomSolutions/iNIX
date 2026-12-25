"""Run static Mach-O LDRA probes under dxrun and QEMU with a temporary root."""
import os
from pathlib import Path
import resource
import runpy
import signal
import struct
import subprocess
import sys
import tempfile

LITERALS = """
    adr x0, literals
    ldp w1, w2, [x0]
    movz w3, #0x0400
    movk w3, #0xf820, lsl #16
    cmp w1, w3
    b.ne fail
    movz w3, #0xec00
    movk w3, #0xf860, lsl #16
    cmp w2, w3
    b.ne fail
    b pass
literals:
    .long 0xf8200400, 0xf860ec00
"""

LOADS = """
    adr x10, value
    add x9, x10, #3984
    ldraa x0, [x9, #-3984]!
    cmp x9, x10
    b.ne fail
    cmp x0, #42
    b.ne fail
    sub x9, x10, #320
    ldrab xzr, [x9, #320]!
    cmp x9, x10
    b.ne fail
    add x9, x10, #512
    ldraa x0, [x9, #-512]
    cmp x0, #42
    b.ne fail
    mov x10, sp
    sub sp, sp, #512
    mov x0, #43
    str x0, [sp, #320]
    ldrab x0, [sp, #320]!
    sub x11, x10, #192
    cmp sp, x11
    b.ne fail
    cmp x0, #43
    b.ne fail
    mov sp, x10
    adr x9, value
    ldraa x0, [x9]
    cmp x0, #42
    b.ne fail
    b pass
    .p2align 3
value:
    .quad 42
"""

INVALID_LOAD = """
    mov x9, #3984
    ldraa x0, [x9, #-3984]!
    b fail
"""

EXIT = """
pass:
    mov x0, #0
    b exit
fail:
    mov x0, #1
exit:
    mov x16, #1
    svc #0x80
"""


def main(dxrun):
    here = Path(__file__).resolve().parent
    macho = runpy.run_path(str(here / "pac676.py"))
    qemu = os.environ.get("QEMU", "qemu-aarch64")
    llvm_mc = os.environ.get("LLVM_MC", "llvm-mc")
    with tempfile.TemporaryDirectory(prefix="ldra814-", dir=os.environ.get("INIX_TEST_TMPDIR")) as work:
        if dxrun is None:
            dxrun = str(Path(work, "dxrun"))
            subprocess.run(["sh", str(here / "build.sh"), dxrun], check=True)
        env = dict(os.environ, DXRUN_PAC="0", DXRUN_NOPATCH="0", DXRUN_PATCH_CHECK="1",
                   DXRUN_TMP=work, DXRUN_CACHE="0")
        cases = (
            ("literals", LITERALS, "arm64", 0, 0),
            ("loads", LOADS, "arm64e", macho["SUB_ARM64E"], 0),
            ("invalid-load", INVALID_LOAD, "arm64e", macho["SUB_ARM64E"], -signal.SIGSEGV),
        )
        for name, asm, arch, subtype, expected in cases:
            obj = subprocess.run(
                [llvm_mc, "-triple", f"{arch}-apple-macos26.0", "-filetype=obj"],
                input=(".text\n" + asm + EXIT).encode(), stdout=subprocess.PIPE, check=True,
            ).stdout
            image = bytearray(macho["wrap"](macho["text_of"](obj)))
            struct.pack_into("<I", image, 8, subtype)
            probe = Path(work, name)
            probe.write_bytes(image)
            probe.chmod(0o755)
            for cpu in ("cortex-a53", "neoverse-n2", "neoverse-v1"):
                result = subprocess.run(
                    [qemu, "-cpu", cpu, dxrun, "-r", work, "-t", f"/{name}"],
                    env=env, capture_output=True, text=True, timeout=30,
                )
                if result.returncode != expected:
                    sys.exit(f"{name} on {cpu}: exit {result.returncode}, expected {expected}\n{result.stderr}")
                marker = "Darwin process got signal 11 (Darwin 11)" if expected else "bytes patched identically"
                if marker not in result.stderr:
                    sys.exit(f"{name} on {cpu}: missing {marker!r}\n{result.stderr}")
                print(f"{name} on {cpu}: passed")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    main(sys.argv[1] if len(sys.argv) > 1 else None)
