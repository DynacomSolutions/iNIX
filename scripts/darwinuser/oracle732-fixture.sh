#!/bin/bash
# 10.INIX-732: Mac oracle that attaches the committed disk image docs/research/artifacts/inix-732/Demo.dmg.
# The image was built on Linux by scripts/bundle/assemble.py make_macos_dmg with the pinned xorriso 1.5.8.pl02 (512-byte Apple partition map).
# It runs scripts/gatekeeper/oracle732.sh on that image and keeps its exit code. The script takes no arguments.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
exec bash "$REPO/scripts/gatekeeper/oracle732.sh" "$REPO/docs/research/artifacts/inix-732/Demo.dmg"
