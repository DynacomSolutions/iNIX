#!/bin/bash
# 10.INIX-929: does this run need the spctl step (and its add-on build)? Prints `spctl=true` or `spctl=false` on stdout (a step appends it to $GITHUB_OUTPUT).
# Reads the environment: BASE (the commit to diff against), COLD_BOOT ("true" in a release run). Run it from the root of a checkout.
# The step runs when: this is a release run (COLD_BOOT=true); there is no base commit (a manual run, a tag); the base cannot be fetched; the diff fails; or a changed file is an
# input of the step (spctl929.py changed). A failure to select is never a skip: every error path prints spctl=true. Only a clean diff with no input in it gives spctl=false.
set -u -o pipefail
BASE=${BASE:-}
case "$BASE" in *[!0]*) ;; *) BASE= ;; esac  # an empty value or all zeros (the `before` of a new branch) is no base
if [ "${COLD_BOOT:-}" = true ]; then echo "release run: the spctl step runs" >&2; echo "spctl=true"; exit 0; fi
if [ -z "$BASE" ]; then echo "no base commit: the spctl step runs" >&2; echo "spctl=true"; exit 0; fi
list=$(mktemp) || { echo "no temp file: the spctl step runs" >&2; echo "spctl=true"; exit 0; }
trap 'rm -f "$list"' EXIT
if git fetch -q --no-tags --depth=1 origin "$BASE" >&2 && git diff --no-renames --name-only "$BASE" HEAD > "$list"; then
  python3 -I scripts/tauri-apple/spctl929.py changed < "$list" || { echo "spctl929.py changed failed: the spctl step runs" >&2; echo "spctl=true"; }
else
  echo "git fetch or git diff failed: the spctl step runs" >&2; echo "spctl=true"
fi
