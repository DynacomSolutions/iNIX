"""10.INIX-396: what each shared probe must do at runtime on a watchOS or visionOS simulator (stdlib, Python 3.9 compatible).

verdict(probe, platform, record) -> (outcome, reason). outcome:
  pass          the probe ran to completion and, where it prints, every PRINTS pattern matches its output
  fail          it trapped, exited non-zero or printed something unexpected
  timeout       it was still running at the time limit (a probe that waits for the network or for a UIKit application): no API result
  skip          the API is newer than the 26.0 simulator runtime (the probe's own `#available` guard returned before calling it): no API result
  inconclusive  exit 0 but the probe prints nothing and its guard can return silently, so nothing observable was asserted
  vm_limit      it trapped because the VM lacks a service the API needs (the crash report names it); no verdict on the API
  blocked       the simulator cannot start an app at all (visionOS system shell crash, a VM limit): no app-based result
expected(probe, platform) -> the outcome the committed evidence records for it. The runtime cell passes only when every probe's outcome equals its expected one, so a
changed result (a regression or a fixed bug) fails the cell until the evidence is updated. Only pass and fail enter the capability matrix (evidence.py).
Probes that print nothing (the media-hw ones) are smoke results: the framework loads and the calls return without a trap. They are listed in SMOKE.
"""
import re

# probe id -> regexes that must all match (re.search, re.M) the whole stdout
PRINTS = {
    "pn-sqlite": [r"^true false false false\n$"],                                       # the insert returned SQLITE_DONE
    "pn-cryptokit": [r"\A239f59ed55e737c77147cf55ad0c1b030b6d7ee748a7426952f9b852d5a935e5 true\ntrue true\ntrue\n(true|false)\n\Z"],  # sha256(payload) and HMAC valid, tamper rejected and round trip, signature valid, Secure Enclave flag
    "pn-coredata": [r"\A0 true\n\Z"],                                                   # the model loaded, the store opened, the context saved
    "pn-swiftdata": [r"\A1\n\Z"],                                                       # one Note fetched back
    "pn-filemanager": [r"\AOptional\(\d{4}-\d\d-\d\d [\d:]+ \+0000\) Optional\(\d+\)\nfile:///.*/probe\.bin\n\Z"],  # file written, timestamp and free space read, coordinated read of the file
    "pn-keychain": [r"\Asigned without keychain-access-groups\nfalse false false 0\n\Z"],  # an ad hoc signed app has no keychain-access-groups entitlement
    "pn-urlsession": [r"^url error -1003 false false$"],                              # 10.INIX-466: example.invalid is not found (cannotFindHost): the simulator has a network path and DNS answers
    "pn-network": [r"^offline or denied .*Network is down$", r"^true false false$"],     # the connection waits (no network in the VM) and the path monitor reports; line order is racy
    "xs-app-groups": [r"\Anil\n\Z"],                                                    # no group container without the entitlement
    "xs-universal-links": [r'\AOptional\("note"\) Optional\("settings"\)\n\Z'],
    "xs-storekit": [r"\A0 \[\]\n\Z"],                                                   # no products and no entitlements without a StoreKit configuration
    "ws-uikit-nstexttable": [r"\A2 4\n\Z"],
    "vs-uikit-nstexttable": [r"\A2 4\n\Z"],
}
# probes whose API is 27.0 only: on a 26.0 runtime the guard returns and prints nothing
API27 = {"ws-system-stat", "vs-system-stat"}
# Silent probes whose API calls are unconditional: reaching exit 0 means the calls ran and did not trap (no usage-string abort, no missing-framework abort)
SMOKE = {"mh-avfoundation", "mh-corebluetooth", "mh-coregraphics", "mh-corelocation", "mh-coreimage", "mh-photos"}
# Silent probes that can return before calling the API (guard on a device, a model file, paired watch or health data): exit 0 proves nothing about the API
WEAK = {"mh-metal", "mh-coreml", "mh-coremotion", "vs-healthkit", "vs-watchconnectivity"}
# probe -> {platform: outcome} where it is not "pass"; every entry names its cause in docs/research/inix-396-runtime-probes.md
EXPECTED = {
    "vs-storyboard": {"visionos": "timeout"},
    "mh-avfoundation": {"watchos": "vm_limit", "visionos": ("vm_limit", "timeout")},  # AVAudioEngine aborts on the missing audio server (watchOS every run; visionOS once, hung once)
    "ui-swiftui-prog": {"visionos": ("pass", "blocked")}, "ui-swiftui-res": {"visionos": ("pass", "blocked")},  # the visionOS shell comes up in some runs only
    "ui-uikit-prog": {"visionos": ("pass", "blocked")}, "ui-uikit-res": {"visionos": ("pass", "blocked")},
}


def verdict(probe, platform, r):
    if r["method"] == "launch":
        if r.get("alive"):
            return "pass", "launched and still running"
        text = (r.get("stdout") or "") + (r.get("stderr") or "")
        if ("SurfBoard" in text and "crashed" in text) or (platform == "visionos" and r.get("phase") == "install" and "no result after" in text):
            return "blocked", "the simulator cannot start an app: " + text.strip()[:200]
        return "fail", "app not running after launch: " + text.strip()[:300]
    if r["timed_out"]:
        return "timeout", "still running at the time limit"
    if r["exit"] != 0:
        frames = " ".join(f for c in r.get("crash") or [] for f in c.get("frames", []))
        if "_ReportRPCTimeout" in frames:  # AURemoteIO::Initialize timed out asking the audio server: the VM has no audio hardware
            return "vm_limit", "audio server RPC timed out (no audio hardware in the VM): AURemoteIO::Initialize aborts"
        return "fail", "exit %s" % r["exit"]
    out = r["stdout"]
    if probe in API27:
        return ("skip", "no output: the 27.0 API is guarded out on the 26.0 runtime") if out == "" else ("pass", "ran")
    if any(not re.search(rx, out, re.M) for rx in PRINTS.get(probe, [])):
        return "fail", "unexpected output: " + out[:200]
    if probe in WEAK:
        return "inconclusive", "exit 0, no output; the probe can return before it calls the API (device, model, paired watch or health data absent)"
    return "pass", ("smoke: exit 0, no output" if probe in SMOKE else "output matches")


def expected(probe, platform):
    """The outcomes the committed evidence accepts: one, or several where the simulator itself is flaky (listed in EXPECTED as a tuple)."""
    if probe in API27:
        return ("skip",)
    if probe in WEAK:
        return ("inconclusive",)
    e = EXPECTED.get(probe, {}).get(platform, "pass")
    return (e,) if isinstance(e, str) else tuple(e)
