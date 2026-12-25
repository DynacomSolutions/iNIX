#!/usr/bin/env python3 -I
"""Offline self-test for the platform-rejection matrix (INIX-034). Standard library only; no SDK, Wine or INIX_* variable needed.

  python3 -I scripts/platform-reject/selftest.py
Checks: the committed lab evidence (6.INIX-029 to 033) plus the probe table covers every platform x kind cell; the classifier and the gap finder reject a
matrix with a hole; the resource-compiler probes (stand-ins) run and fail with their asserted diagnostic while their control succeeds; synthetic tvOS bundles
lacking a resource, or built from iOS binaries, are rejected with a specific check. Scratch is under $INIX_TEST_TMPDIR (default: the system temporary directory).
"""
import importlib.util, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts", "bundle")]
import matrix
from assemble import assemble
from common import make_macho

T = tempfile.mkdtemp(prefix="inix034-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails, count = [], [0]


def expect(cond, msg):
    count[0] += 1
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


try:
    # 1. Coverage of the matrix.
    led = matrix.ledger(os.path.join(REPO, "docs", "research", "evidence"))
    cov = matrix.merged(led)
    expect(not matrix.gaps(cov), f"every platform x kind cell is covered or not applicable (gaps: {matrix.gaps(cov)})")
    expect(all(led[p][k] for p in ("ios", "ios-extensions", "tvos", "macos", "catalyst") for k in ("unavailable_symbol",)), "every lab family reuses an unavailable-symbol negative of its own lab")
    expect(led["ios-extensions"]["extension_unsafe"] and led["ios"]["wrong_sdk"] and led["tvos"]["missing_resource"], "iOS extension, iOS SDK and tvOS resource negatives are reused from the labs")
    hole = {p: {k: list(v) for k, v in d.items()} for p, d in cov.items()}
    hole["tvos"]["wrong_sdk"] = []
    expect(matrix.gaps(hole) == [("tvos", "wrong_sdk")], "a matrix with a missing tvOS wrong-SDK negative is reported as a gap")
    expect(matrix.classify("neg-wrong-sdk-simulator-x86_64") == ("wrong_sdk", "neg-wrong-sdk") and matrix.classify("ctl-ios-only-api-ios")[0] is None, "classifier maps suffixed ids and ignores controls")
    ids = [p["id"] for p in matrix.PROBES]
    expect(len(ids) == len(set(ids)), "probe ids are unique")
    expect(all(p["kind"] in matrix.KINDS and p["platform"] in matrix.PLATFORMS for p in matrix.PROBES), "probe kinds and platforms are known")
    expect(all(p.get("control") or p["expect"] for p in matrix.PROBES) and all(all(len(e) > 12 for e in p.get("expect", [])) for p in matrix.PROBES), "every negative probe asserts a specific diagnostic")

    # 2. Resource-compiler probes run offline (Python stand-ins).
    for p in matrix.PROBES:
        if p["tool"] != "standin":
            continue
        os.makedirs(os.path.join(T, "o"), exist_ok=True)
        r = subprocess.run([x.replace("{repo}", REPO).replace("{w}", T) for x in p["argv"]], capture_output=True, text=True)
        out = r.stdout + r.stderr
        if p.get("control"):
            expect(r.returncode == 0, f"{p['id']}: the control succeeds")
        else:
            expect(r.returncode != 0 and all(e in out for e in p["expect"]), f"{p['id']}: rejected with {p['expect'][0]!r}" + ("" if r.returncode != 0 else " (exit 0)"))

    # 3. Synthetic tvOS bundles: a missing resource, and iOS binaries presented as tvOS, are rejected.
    tv = load("tvos_verify", os.path.join(REPO, "scripts", "tvos-lab", "verify.py"))
    RES = os.path.join(REPO, "examples", "tvos-lab", "Resources")
    FW = lambda *n: [f"/System/Library/Frameworks/{x}.framework/{x}" for x in n] + ["/usr/lib/libSystem.B.dylib"]

    def build(tag, plat="appletvos", exe_plat="appletvos", privacy=True, ext=True):
        d = os.path.join(T, tag); os.makedirs(d)
        cpu = (0x100000c, 0)
        open(f"{d}/exe", "wb").write(make_macho(exe_plat, deps=FW("SwiftUI", "UIKit", "AVKit", "AVFoundation", "GameController", "TVUIKit", "Foundation"), minos=(27, 0), cpu=cpu))
        open(f"{d}/ext", "wb").write(make_macho(exe_plat, deps=FW("TVServices", "Foundation"), minos=(27, 0), cpu=cpu))
        sdk = {"canonical": f"{plat}27.0", "version": "27.0"}
        e = dict(kind="appex", platform=plat, name="TopShelf", bundle_id="uk.co.dynacom.inix.tvoslab.topshelf", min_os="27.0", sdk=sdk, executable=f"{d}/ext", partial_plists=[os.path.join(RES, "TopShelf-Info.plist")])
        spec = dict(kind="app", platform=plat, name="TVLab", bundle_id="uk.co.dynacom.inix.tvoslab", min_os="27.0", sdk=sdk, executable=f"{d}/exe", partial_plists=[os.path.join(RES, "Info.plist")],
                    plugins=[e] if ext else [], **({"privacy": os.path.join(RES, "PrivacyInfo.xcprivacy")} if privacy else {}))
        return assemble(spec, d)

    failed = lambda app, **kw: [k for k, v in tv.verify(app, "appletvos", **kw).items() if not v]
    good = build("good")
    expect(not failed(good), f"a synthetic tvOS bundle passes ({len(tv.verify(good, 'appletvos'))} checks)")
    for label, want, app in (("tvOS bundle without PrivacyInfo.xcprivacy", "PrivacyInfo.xcprivacy present", build("nopriv", privacy=False)),
                             ("tvOS bundle without the Top Shelf extension", "Top Shelf extension is PlugIns/TopShelf.appex", build("noext", ext=False)),
                             ("tvOS bundle built from iOS binaries (no silent iOS fallback)", "LC_BUILD_VERSION platform appletvos", build("iosbin", exe_plat="iphoneos"))):
        f = failed(app)
        expect(any(want in k for k in f), f"{label} is rejected ({want})" + ("" if any(want in k for k in f) else f": got {f[:3]}"))
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed of {count[0]}" if fails else f"self-test passed ({count[0]} assertions)")
sys.exit(1 if fails else 0)
