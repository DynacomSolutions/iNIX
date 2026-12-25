"""Stand-in for air2spv.py in the runtime's INIX_AIR2SPV: cached.py LIB.metallib OUT links OUT to the sweep's result for that library, found by sha256.
The sweep runs on the CPU before any GPU work, so the GPU batch stays one process at a time without waiting on Python."""
import hashlib, json, os, sys
index = json.load(open(os.environ["INIX_613_TX_INDEX"]))
key = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
if key not in index: print("library not in the sweep", key); sys.exit(1)
d = index[key]
if not os.path.exists(os.path.join(d, "library.txt")): print(open(d + ".log", errors="replace").read()[-400:]); sys.exit(1)
os.symlink(d, sys.argv[2])
