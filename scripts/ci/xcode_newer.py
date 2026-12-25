#!/usr/bin/env python3
"""10.INIX-431: advisory freshness check. Warns when the public Cirrus image list has a stable Xcode newer than the pinned SDK.

  python3 -I scripts/ci/xcode_newer.py          # CI, pushes to main: prints a ::warning:: annotation, always exits 0
  python3 -I scripts/ci/xcode_newer.py --self-test

One anonymous GHCR tag-list request, no image pull. Beta, rc and `latest` tags are ignored (the beta lane is tracked separately).
"""
import json, os, re, sys, urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sdk"))
import xcode_images  # noqa: E402

REPO = "cirruslabs/macos-tahoe-xcode"


def version(tag):
    return tuple(int(x) for x in tag.split(".")) if re.fullmatch(r"\d+(\.\d+)*", tag) else None


def newer(tags, pinned):
    """Newest stable tag above the pinned one, or None."""
    top = max((v for v in map(version, tags) if v), default=None)
    return ".".join(map(str, top)) if top and top > version(pinned) else None


def tags():
    get = lambda url, **h: urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30).read()
    tok = json.loads(get(f"https://ghcr.io/token?scope=repository:{REPO}:pull"))["token"]
    return json.loads(get(f"https://ghcr.io/v2/{REPO}/tags/list?n=1000", Authorization=f"Bearer {tok}"))["tags"]


def self_test():
    t = ["27", "27-beta-4", "27.1", "26.5", "26.5-beta", "27.2-rc", "latest"]
    assert newer(t, "27") == "27.1" and newer(t, "27.1") is None and newer(t, "28") is None and newer(["latest"], "27") is None
    assert newer(["26.10", "26.9"], "26.9") == "26.10"  # numeric, not lexical
    print("xcode_newer self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    pinned = xcode_images.PINS[xcode_images.STABLE["pin"]]["tag"]
    try:
        n = newer(tags(), pinned)
    except Exception as e:  # advisory: an unreachable registry must not fail the build
        print(f"::notice::Xcode freshness check skipped: {e}")
        sys.exit(0)
    print(f"::warning::Xcode {n} is out; the SDK pin is {pinned} (scripts/sdk/xcode_images.py). Bump the pin in a pull request." if n else f"Xcode pin {pinned} is the newest stable Cirrus image.")
