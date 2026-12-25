#!/bin/sh
# 10.INIX-743: CHMOD for inix-xcodebuild archive. Swift Build's SetMode runs `$(CHMOD) -RH MODE PATH` for an Apple platform (BSD chmod's -H: follow
# a symbolic link given on the command line). GNU coreutils chmod has -H from 9.5 only (Ubuntu 24.04 has 9.4, the runner image); GNU chmod -R
# already follows a link given on the command line and does not follow links met in the walk, which is what BSD -RH does.
if [ "${1:-}" = -RH ]; then shift; exec chmod -R "$@"; fi
exec chmod "$@"
