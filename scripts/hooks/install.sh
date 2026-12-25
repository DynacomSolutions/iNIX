#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
git -C "$repo_root" config core.hooksPath scripts/hooks
echo "Configured core.hooksPath=scripts/hooks"
