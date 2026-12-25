#!/usr/bin/env python3
"""10.INIX-740: a `simctl launch` that fails with NSPOSIXErrorDomain 64 on a VM host is skipped (unsupported-on-host), never a pass. No Mac needed.
    python3 -I scripts/runner/selftest_vm_launch740.py"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "install"))
import vm_diag as D  # noqa: E402
import sim_watchvision as V  # noqa: E402

E64 = ["An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=64)", "Error Domain=NSPOSIXErrorDomain Code=64 \"x\"", "error domain=nsposixerrordomain code=64"]
OTHER = ["An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=3)", "FBSOpenApplicationServiceErrorDomain code=1", "no result after 45s", "(domain=NSPOSIXErrorDomain, code=640)", ""]


def main():
    o = D.launch_outcome
    assert D.UNSUPPORTED == "skipped: unsupported-on-host"
    for t in E64:
        assert o(1, t, True) == D.UNSUPPORTED, t
        assert o(1, t, False) == "fail" and o(1, t, None) == "fail", t
        assert o(0, t, True) == "pass"
    for t in OTHER:
        assert o(1, t, True) == "fail", t
    assert o(124, "no result after 45s", True) == "fail" and o(0, "", None) == "pass"
    k = {"runtime": "visionOS 26.0", "control_stock_app": {"bundle": "com.apple.Preferences", "exit": 0, "output": ""}}
    case = lambda out: {"steps": {"install": {"exit": 0}, "launch": {"exit": 1, "output": out, "alive_after_3s": False}}}
    assert V.verdict(k, case(E64[0]), True) == "skipped: unsupported-on-host"
    assert V.verdict(k, case(E64[0]), False) == "not met" and V.verdict(k, case(E64[0])) == "not met"
    assert V.verdict(k, case(OTHER[0]), True) == "not met" and V.verdict(k, case(OTHER[3]), True) == "not met"
    assert V.verdict(k, {"steps": {"install": {"exit": 0}, "launch": {"exit": 0, "alive_after_3s": True}}}, True) == "met"
    assert not V.met(case(E64[0]))
    real = D.run
    try:
        for fake, want in (((0, "1\n"), True), ((0, "0"), False), ((0, ""), None), ((0, "2"), None), ((0, "unknown oid"), None), ((127, "sysctl missing"), None), ((1, "1"), None)):
            D.run = lambda *a, _f=fake, **k: _f
            assert D.vmm_present() is want, (fake, want)
    finally:
        D.run = real
    print("selftest_vm_launch740: PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("selftest_vm_launch740: FAIL", e)
        sys.exit(1)
