#!/bin/bash
# 10.INIX-723: the 7.INIX-448 Mac job (scripts/signing/vm_arm64e_swift.sh) through xctest-oracle.yml (script=this file, runner=xcode27), now that
# codesign-verify-inix-448.yml is gone. The Linux side is scripts/darwinuser/pac723.py; its `extract` reads the markers below. Always exits 0.
cd "$(dirname "$0")/../.." || exit 1
echo "=====INIX-448-RESULTS-BEGIN====="
bash scripts/signing/vm_arm64e_swift.sh docs/research/artifacts/inix-448
echo "=====INIX-448-RESULTS-END====="
exit 0
