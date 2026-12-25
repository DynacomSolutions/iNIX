#!/bin/sh
# 2.INIX-412: swift-frontend starts macro plugins with an empty environment. A plugin that is this script puts the variable back, then runs the real plugin (build.sh writes the path in place of @WRAPPED@; the plugin has no environment to read it from).
export SWIFT_DETERMINISTIC_HASHING=1
exec @WRAPPED@ "$@"
