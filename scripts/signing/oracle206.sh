#!/bin/bash
# 10.INIX-724: the 7.INIX-206/429 Mac job (scripts/signing/vm_arm64e_pac.sh) through xctest-oracle.yml (script=this file, runner=xcode27), now that
# codesign-verify-inix-206.yml is gone. The Linux side is scripts/darwinuser/pac724.py; its `extract` reads the markers below. Always exits 0.
cd "$(dirname "$0")/../.." || exit 1
echo "=====INIX-206-RESULTS-BEGIN====="
bash scripts/signing/vm_arm64e_pac.sh docs/research/artifacts/inix-206 docs/research/artifacts/inix-429
echo "=====INIX-206-RESULTS-END====="
exit 0
