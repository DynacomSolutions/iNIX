"""INIX-140: clang flags that keep arm64_32 Objective-C linkable with ld64.lld. Import with sys.path pointing at scripts/lib.

ld64.lld 23.1.3 has no objc_msgSend$<selector> stub synthesis for arm64_32 (lld/MachO/Arch/ARM64_32.cpp, ARM64_32::writeObjCMsgSendStub
calls fatal("TODO: implement this")), while clang emits those calls for any AArch64 target once -mlinker-version is 811.2 or newer.
The flags apply to arm64_32 only; every other architecture keeps selector stubs. See docs/research/inix-140-arm64-32-objc.md.
"""
ARM64_32_FLAGS = ["-fno-objc-msgsend-selector-stubs", "-fno-objc-msgsend-class-selector-stubs"]


def objc_stub_flags(target):
    """target: a clang/swiftc triple (arm64_32-apple-watchos10.0) or a bare architecture name."""
    return list(ARM64_32_FLAGS) if str(target).split("-")[0] == "arm64_32" else []
