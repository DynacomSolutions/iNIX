#!/bin/bash
# 10.INIX-899: Mac capture of `wsprobe virtual-join` in the logged-in user's Aqua session (sudo -n launchctl asuser, as runtime-sim.yml does).
JOIN_SESSION=aqua
. "$(dirname "$0")/oracle899_join.sh"
