"""Run the 15.815 exception port fixture in a temporary Darwin root."""
import os
from pathlib import Path
import resource
import runpy
import struct
import subprocess
import sys
import tempfile


def main(dxrun=None):
    here = Path(__file__).resolve().parent
    macho = runpy.run_path(str(here / "pac676.py"))
    cc = os.environ.get("CC", "clang")
    qemu = os.environ.get("QEMU", "qemu-aarch64")
    with tempfile.TemporaryDirectory(prefix="mach-exception815-", dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
        work = Path(tmp)
        if dxrun is None:
            dxrun = str(work / "dxrun")
            subprocess.run(["sh", str(here / "build.sh"), dxrun], check=True)
        script = work / "fixture.ld"
        script.write_text(
            f"SECTIONS {{ . = {macho['TEXT_VM']:#x}; "
            ".text : { *(.text.entry) *(.text*) *(.rodata*) } "
            "/DISCARD/ : { *(.eh_frame*) *(.note*) *(.comment*) } }\n",
            encoding="ascii",
        )
        code = work / "fixture.bin"
        subprocess.run(
            [cc, "--target=aarch64-linux-gnu", "-O2", "-ffreestanding", "-fno-stack-protector",
             "-fno-pie", "-nostdlib", "-static", "-fuse-ld=lld",
             f"-Wl,-T,{script},-e,fixture,--oformat=binary",
             str(here / "fixtures/mach_exception815.c"), "-o", str(code)],
            check=True,
        )
        image = bytearray(macho["wrap"](code.read_bytes()))
        struct.pack_into("<I", image, 8, 0)  # arm64
        probe = work / "probe"
        probe.write_bytes(image)
        probe.chmod(0o755)
        env = dict(os.environ, DXRUN_PAC="0", DXRUN_NOPATCH="0", DXRUN_TMP=tmp, DXRUN_CACHE="0")
        result = subprocess.run(
            [qemu, "-cpu", "neoverse-n2", dxrun, "-r", tmp, "-t", "/probe"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            sys.exit(f"Mach exception fixture exit {result.returncode}\n{result.stderr}")
        print("Mach exception ports, fault recovery and signal fallback passed")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    main(*sys.argv[1:])
