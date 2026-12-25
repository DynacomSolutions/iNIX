#!/bin/sh
W=<data-dir>/scratch/20261206-metal-814
E=<data-dir>/scratch/20261205-engine-upload/engine-pack.py
echo "env present:"; for n in BTS_CONTENT_S3_URL BTS_CONTENT_BUCKET BTS_CONTENT_READ_TOKEN BTS_CONTENT_TOKEN; do [ -n "$(printenv $n)" ] && echo "  $n set" || echo "  $n MISSING"; done
df -h $W | tail -1
mkdir -p $W/engine $W/work
python3 -I $E fetch --manifest-key engines/ue-5.9-mac-arm64-cl60738873-build/manifest-0770f5718a88d712417a28fa2524dc6d835d1809d79ec18b0cc4cd16c49fba23.json --manifest-sha256 0770f5718a88d712417a28fa2524dc6d835d1809d79ec18b0cc4cd16c49fba23 --destination $W/engine/UE_5.9-mac --work $W/work
echo "fetch rc=$?"
