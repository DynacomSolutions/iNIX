#!/bin/bash
# 14.INIX-837: the two feature-flag rules sim-launch uses but no Mac record shows yet (INFERRED): Global.plist overrides
# Domain/<Domain>.plist, and an entry with DisclosureRequired is on only when GlobalDisclosures.plist has its uuid Disclosed.
# Not a Mac run of its own: a Mac capture script that has a booted device calls it,  bash "$HERE/ffcheck837_mac.sh" UDID,
# and its lines ("== FF837 ...") go into that capture's record. It prints every flag where Global.plist and the domain file disagree,
# every launchd job key guarded by such a flag or by a DisclosureRequired flag, and `launchctl print` of those jobs, so the record shows
# which outcome launchd_sim took.
set -uo pipefail
udid=$1
rr=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["runtimeRoot"])')
python3 - "$rr" <<'EOF' > "${TMPDIR:-/tmp}/ff837-jobs.txt"
import glob, os, plistlib, sys
rr = sys.argv[1]; ffd = os.path.join(rr, "System/Library/FeatureFlags")
def load(p):
    try: return plistlib.load(open(p, "rb"))
    except Exception: return {}
glob_ = load(os.path.join(ffd, "Global.plist")); disc = load(os.path.join(ffd, "GlobalDisclosures.plist")); doms = {}
def dom(d):
    if d not in doms: doms[d] = load(os.path.join(ffd, "Domain", d + ".plist"))
    return doms[d]
def on(e): return isinstance(e, dict) and (bool(e["Enabled"]) if "Enabled" in e else e.get("DevelopmentPhase") == "FeatureComplete")
odd = set()
for d, fl in glob_.items():
    for n, ge in fl.items():
        de = dom(d).get(n)
        if on(ge) != on(de): odd.add(d + "/" + n); print("== FF837 GLOBAL-DIFFERS %s/%s global %r domain %r" % (d, n, ge, de), file=sys.stderr)
def walk(v, path, out):
    if isinstance(v, dict):
        for k in ("#IfFeatureFlagEnabled", "#IfFeatureFlagDisabled"):
            if k in v: out.append(("/".join(map(str, path)), k, v[k]))
        for k, x in v.items(): walk(x, path + [k], out)
    elif isinstance(v, list):
        for i, x in enumerate(v): walk(x, path + [i], out)
for p in sorted(glob.glob(os.path.join(rr, "System/Library/Launch*/*.plist"))):
    job = load(p); out = []; walk(job, [], out)
    for path, k, f in out:
        d, _, n = f.partition("/"); e = (glob_.get(d) or {}).get(n) or dom(d).get(n)
        dr = isinstance(e, dict) and e.get("DisclosureRequired")
        if f in odd or dr:
            print("== FF837 JOB %s %s %s %s %s" % (job.get("Label"), path, k, f, ("DisclosureRequired %s Disclosed %s" % (dr, (disc.get(dr) or {}).get("Disclosed"))) if dr else "Global differs"), file=sys.stderr)
            print(job.get("Label"))
EOF
for l in $(sort -u "${TMPDIR:-/tmp}/ff837-jobs.txt"); do
  echo "== FF837 launchctl print $l:"
  { xcrun simctl spawn "$udid" launchctl print "system/$l" 2>/dev/null || xcrun simctl spawn "$udid" launchctl print "user/501/$l" 2>&1; } \
    | grep -E "^\s*(state|program|path|disabled)|matching|event|endpoints|com\." | head -60 | sed 's/^/== FF837   /'
done
echo "== FF837 done"
