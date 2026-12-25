#!/usr/bin/env python3
"""Offline self-test for scripts/lib/objc_stubs.py (INIX-140) and lld_path.py (INIX-418) and board_refs.py.  python3 -I scripts/lib/selftest.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from objc_stubs import objc_stub_flags

assert objc_stub_flags("arm64_32-apple-watchos10.0") == ["-fno-objc-msgsend-selector-stubs", "-fno-objc-msgsend-class-selector-stubs"]
assert objc_stub_flags("arm64_32") == objc_stub_flags("arm64_32-apple-watchos10.0")
for t in ("arm64-apple-watchos26.0", "arm64e-apple-ios27.0", "arm64-apple-watchos10.0-simulator", "arm64-apple-ios17.0-simulator", "arm64", "armv7k-apple-watchos2.0"):
    assert objc_stub_flags(t) == [], t
from lld_path import ld64_lld
import tempfile
_d = tempfile.mkdtemp(); _p = os.path.join(_d, "ld64.lld"); open(_p, "w").write("#!/bin/sh\n"); os.chmod(_p, 0o755)
os.environ["INIX_LLD_ARM64E"] = _p
assert ld64_lld("/llvm", "arm64_32-apple-watchos10.0") == ld64_lld("/llvm", "arm64_32") == _p
for t in ("arm64-apple-watchos26.0", "arm64-apple-watchos10.0-simulator", "arm64e-apple-ios27.0", "arm64"):
    assert ld64_lld("/llvm", t) == "/llvm/ld64.lld", t
os.environ["INIX_LLD_ARM64E"] = _d + "/gone"  # 10.INIX-565: a stale path must stop with a message, not reach clang as "invalid linker name"
try:
    ld64_lld("/llvm", "arm64_32")
    raise AssertionError("a missing INIX_LLD_ARM64E must stop")
except SystemExit as e:
    assert "not an executable" in str(e), e
del os.environ["INIX_LLD_ARM64E"]
try:
    ld64_lld("/llvm", "arm64_32")
    raise AssertionError("arm64_32 without INIX_LLD_ARM64E must stop")
except SystemExit:
    pass
print("ok   lld_path: patched lld for arm64_32 only, and it is required there")
print("ok   objc_stubs: arm64_32 gets the flags, other architectures none")

import board_refs
_board = """## 7. Watch
| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |
|---|---|---|---|---|---|---|---|
| 302 | Watch packaging | todo | a | b | | | Open.<br>Was INIX-436. |
| INIX-77 | Row with an old id cell | done | a | b | | | Done. |
## 10. Mac
| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |
|---|---|---|---|---|---|---|---|
| 377 | Runtime cells | done | a | b | | | Was INIX-422. |
| 489 | Same old id as the next epic | done | a | b | | | Was INIX-922. |
## 14. Display
| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |
|---|---|---|---|---|---|---|---|
| 780 | Other row with the same old id | todo | a | b | | | Was INIX-922. |
"""
for ref in ("7.INIX-436", "INIX-436", "7.302", "302", "7.INIX-77", "10.INIX-422", "10.INIX-922", "14.INIX-922", "INIX-922"):
    assert board_refs.exists(_board, ref), ref
for ref in ("10.INIX-436", "8.INIX-436", "INIX-9999", "7.INIX-9999", "7.999", "10.302", "INIX-43", "INIX-4360", "bad", ""):
    assert not board_refs.exists(_board, ref), ref  # a reference no row holds, or the wrong epic, never resolves
assert board_refs.find(_board, "10.INIX-922")["id"] == "489" and board_refs.find(_board, "14.INIX-922")["id"] == "780"
assert board_refs.statuses(_board)["7.INIX-436"] == "todo" and board_refs.statuses(_board)["10.377"] == "done" and "7.INIX-9999" not in board_refs.statuses(_board)
for ref in ("7.INIX-436", "INIX-436", "7.302", "302", "mo-2iozbb"):
    assert board_refs.exists(None, ref), ref
for ref in ("bad", "", "7.INIX-foo", "mo-"):
    assert not board_refs.exists(None, ref), ref
with tempfile.TemporaryDirectory() as _td:
    assert board_refs.load_optional(_td) is None
    open(os.path.join(_td, "TASKS.md"), "w", encoding="utf-8").write(_board)
    assert board_refs.load_optional(_td) == _board
print("ok   board_refs: old and numeric row references resolve, a wrong epic or an unknown id does not")
