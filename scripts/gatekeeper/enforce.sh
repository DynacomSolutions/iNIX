#!/bin/bash
# 8.INIX-297: can this runner VM switch Gatekeeper assessments on for the job? Prints state before and after; changes only this ephemeral VM, never the cluster.
echo "user: $(id)"; echo "gui session: $(stat -f %Su /dev/console 2>&1)"
echo "== before"; spctl --status 2>&1
echo "== sudo"; sudo -n true 2>&1 && echo "passwordless sudo: yes" || echo "passwordless sudo: no"
echo "== managed policy"; profiles status -type enrollment 2>&1 | head -n 4; ls /Library/Managed\ Preferences 2>&1 | head -n 5
echo "== enable"
sudo -n spctl --global-enable 2>&1; echo "global-enable exit: $?"
spctl --status 2>&1
if spctl --status 2>&1 | grep -q disabled; then sudo -n spctl --master-enable 2>&1; echo "master-enable exit: $?"; spctl --status 2>&1; fi
echo "== after"; spctl --status 2>&1
spctl --status 2>&1 | grep -q 'assessments enabled'
