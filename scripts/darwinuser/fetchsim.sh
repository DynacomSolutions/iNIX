#!/bin/sh
# 4.INIX-597: unpack a simulator runtime from the public Cirrus image into a directory, without a Mac and without reassembling a disk image.
#   scripts/darwinuser/fetchsim.sh WORK [ASSET RESTORE_DMG]    default: iOS 27.0 (24A434)
# The runtime's dmg is a plain file on the Data volume; sysvol.py reads it through the lazy layer reader and 7zz unpacks it. Sample content is
# left out. 7zz refuses links that leave a directory and writes an empty file instead, so they are made again from its log. The simulator's
# shared cache is patched once (mkroot.py simpatch, simunpac). Needs INIX_PYDEPS, INIX_LAYER_CACHE and ZZ (7zz). About 13 GB unpacked.
# 10.INIX-674: FETCHSIM_NO_PATCH=1 leaves the cache file as Apple ships it (no byte rewrite of an Apple file). The watchOS and visionOS
# lanes (wv674.sh) run on such a cache: dyld_sim and the processes they start run under dxrun without the rewrite.
set -eu
here=$(cd "$(dirname "$0")" && pwd); W=$1; A=${2:-com_apple_MobileAsset_iOSSimulatorRuntime/3e800c38767f9f2c5fc86acdad7adf44565e051a.asset}; D=${3:-043-70362-657.dmg}
mkdir -p "$W/logs" "$W/sim"; dmg="$W/runtime-$D"; log="$W/logs/7zz-$D.log"
# 10.INIX-761: streamed to disk (sysvol_stream.py), not built in memory: a CI pod has 24 GiB
[ -s "$dmg" ] || SYSVOL_NAME=Data timeout 7200 python3 -I "$here/sysvol_stream.py" "/System/Library/AssetsV2/$A/AssetData/Restore/$D" "$dmg"
timeout 7200 "${ZZ:-7zz}" x -y -snl "-o$W/sim" '-xr!SampleContent' "$dmg" > "$log" 2>&1 || true
python3 -I - "$W/sim" "$log" <<'PY'
import os, re, sys
n = 0
for l in open(sys.argv[2], errors="replace"):
    m = re.match(r"ERROR: Dangerous link path was ignored : (.*) : (\S.*)$", l.rstrip("\n"))
    if not m: continue
    p = os.path.join(sys.argv[1], m.group(1))
    if os.path.isfile(p) and not os.path.islink(p) and not os.path.getsize(p): os.unlink(p)
    if not os.path.lexists(p): os.symlink(m.group(2), p); n += 1
print("links", n)
PY
[ -n "${FETCHSIM_NO_PATCH:-}" ] && { echo "cache left unpatched (FETCHSIM_NO_PATCH)"; exit 0; }
for r in "$W"/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot; do
  python3 -I "$here/mkroot.py" simpatch "$r"; python3 -I "$here/mkroot.py" simunpac "$r"
  python3 -I "$here/mkroot.py" simjitperm "$r"   # 10.INIX-830: WebKit's JIT write-protect read (S3_6_C15_C1_5) in the simulator cache, as for the macOS root
done
