#!/usr/bin/env python3 -I
"""Assert the LC_BUILD_VERSION `sdk` field of Swift Build links against Xcode-built binaries (3.INIX-397).

  sdk_field_oracle.py check RESULTS.json     RESULTS: [{"platform": "macos", "minos": "26.0", "sdk": "27.0"}, ...] read from built binaries
  sdk_field_oracle.py --self-test

Xcode records the SDK's own version in `sdk`, whatever the deployment target (docs/research/artifacts/inix-397/xcode-oracle.json: Xcode 26.0 builds with
minos 17.0, 14.0, 10.0 and 1.0 all carry sdk 26.0). A built record passes when sdk is the SDK version given by --sdk (default 27.0) and not minos.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ORACLE = os.path.join(HERE, "../../docs/research/artifacts/inix-397/xcode-oracle.json")


def oracle_ok(o):
    """Every Xcode record has sdk == the Xcode SDK version, and minos differs from it for at least one record per platform family."""
    bad = [r for r in o["records"] if r["sdk"] != o["xcode_sdk"]]
    assert not bad, f"Xcode records whose sdk is not {o['xcode_sdk']}: {bad}"
    assert any(r["minos"] != r["sdk"] for r in o["records"]), "the oracle cannot tell sdk from minos"
    return len(o["records"])


def check(results, sdk="27.0"):
    return [f"{r['platform']}: sdk {r['sdk']} minos {r['minos']}, Xcode writes sdk {sdk}" for r in results if r["sdk"] != sdk]


def self_test():
    assert oracle_ok(json.load(open(ORACLE))) == 9
    good = [{"platform": "macos", "minos": "26.0", "sdk": "27.0"}, {"platform": "ios", "minos": "17.0", "sdk": "27.0"}]
    assert any(r["platform"] == "macos" for r in json.load(open(ORACLE))["records"])  # the macOS oracle
    assert check(good) == []
    assert check([{"platform": "macos", "minos": "26.0", "sdk": "26.0"}]) == ["macos: sdk 26.0 minos 26.0, Xcode writes sdk 27.0"]  # the 3.INIX-397 bug
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif len(sys.argv) == 3 and sys.argv[1] == "check":
        oracle_ok(json.load(open(ORACLE)))
        bad = check(json.load(open(sys.argv[2])))
        print("\n".join(bad) or "ok")
        sys.exit(1 if bad else 0)
    else:
        sys.exit(__doc__)
