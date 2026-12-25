#!/bin/sh
# mo-v3vqcw: write DIR/config.json, the registry login that buildctl and docker read from DOCKER_CONFIG=DIR. The password is never a program argument.
#   TOKEN=... sh scripts/release/registry-login.sh REGISTRY USER DIR
set -eu
[ $# -eq 3 ] && [ -n "$1" ] && [ -n "$2" ] && [ -n "${TOKEN:-}" ] || { sed -n 2,3p "$0" >&2; exit 2; }
umask 077; mkdir -p "$3"
auth=$(printf '%s:%s' "$2" "$TOKEN" | base64 | tr -d '\n')  # printf is a shell builtin
printf '{"auths":{"%s":{"auth":"%s"}}}\n' "$1" "$auth" > "$3/config.json"
