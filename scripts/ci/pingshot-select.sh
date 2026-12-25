#!/bin/sh
# 10.INIX-912: does the lane projgen need its PingApp screenshot (examples/consumer-ci/check.sh step 15d, scripts/render/pingshot-lane.sh)?
# The screenshot boots SpringBoard cold (about 5 minutes under qemu), so it runs only when it can change the result. It prints three lines for $GITHUB_ENV:
# INIX_PINGSHOT=run|skip, INIX_PINGSHOT_REASON=TEXT and INIX_CHECK_TIMEOUT=SECONDS (the limit of examples/consumer-ci/check.sh: 1500 with the screenshot, 1080 without, so that
# a lane that skips it keeps about the 20 minute job limit it had before 10.INIX-912; the job limit is 30). Run order of the rules:
#   1. a release run (INIX_PINGSHOT_COLD=true, the cold_boot input of consumer-setup.yml): run
#   2. a Mac reference is in docs/research/artifacts/inix-912 (the gate is binding): run
#   3. a file changed between HEAD^ and HEAD is an input of the screenshot (the files of sb-lsd-seed-inputs.sh, the SpringBoard stack, plus the files below): run
#   4. no answer (no HEAD^, a failed diff): run, never a silent skip
#   5. else skip
# HEAD^ is the tip of the base in a pull request (the merge commit) and the previous commit on main (a squash merge), so the checkout needs depth 2.
# INIX_PINGSHOT_REF_DIR and INIX_PINGSHOT_CHANGED (a file list, one a line) exist for scripts/ci/selftest_pingshot912.py only.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); R=$(cd "$HERE/../.." && pwd)
say() { echo "INIX_PINGSHOT=$1"; echo "INIX_PINGSHOT_REASON=$2"; echo "INIX_CHECK_TIMEOUT=$([ "$1" = run ] && echo 1500 || echo 1080)"; echo "pingshot-select: $1 ($2)" >&2; exit 0; }
[ "${INIX_PINGSHOT_COLD:-}" != true ] || say run "release run"
REFDIR=${INIX_PINGSHOT_REF_DIR:-$R/docs/research/artifacts/inix-912}
[ -z "$(ls "$REFDIR"/mac-pingapp-*.png 2>/dev/null | head -n 1)" ] || say run "a Mac reference exists: the gate is binding"
if [ -n "${INIX_PINGSHOT_CHANGED+x}" ]; then CH=$INIX_PINGSHOT_CHANGED
else CH=$(git -C "$R" diff --no-renames --name-only HEAD^ HEAD 2>/dev/null) || say run "no answer from git diff HEAD^ HEAD"
fi
[ -n "$CH" ] || say run "no changed file listed"
# the files of the screenshot: the SpringBoard stack that the seed key reads (the folders below are its DIRS, so a new file counts), then the lane's own files
OWN="scripts/render/pingshot-lane.sh scripts/ci/pingshot-select.sh scripts/darwinuser/imgcmp.py scripts/darwinuser/sb865_evict.py scripts/darwinuser/oracle912.sh"
IN=$( { sh "$HERE/sb-lsd-seed-inputs.sh" files; for f in $OWN; do echo "$f"; done; } 2>/dev/null ) || say run "no input list"
HIT=
for f in $CH; do  # paths with no blank in this repository
  case "$f" in examples/xcodegen-protobuf/*|docs/research/artifacts/inix-912/*|scripts/darwinuser/devicetypes/*|scripts/darwinuser/dxrun/*|scripts/darwinuser/simbridge/*|scripts/darwinuser/simfb/*|scripts/darwinuser/iosurf/*) HIT=$f; break ;; esac
  if echo "$IN" | grep -qxF "$f"; then HIT=$f; break; fi
done
[ -z "$HIT" ] || say run "input changed: $HIT"
say skip "no input of the screenshot changed, and no Mac reference exists yet"
