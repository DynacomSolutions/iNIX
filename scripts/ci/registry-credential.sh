#!/bin/sh
# 10.INIX-894: usage: registry-credential.sh OUTFILE   trade the GitHub Actions OIDC token of this job for a fresh registry release credential and write it to OUTFILE
# (mode 0600): line 1 the user name, line 2 the password. The exchange is the one of .github/scripts/registry-release-login.sh (a verbatim copy of Runwarden's), but it
# writes a file for oras-replica.sh instead of GITHUB_ENV. Needs RUNWARDEN_RELEASE_LOGIN_URL, ACTIONS_ID_TOKEN_REQUEST_URL and ACTIONS_ID_TOKEN_REQUEST_TOKEN
# (and RUNWARDEN_RELEASE_LOGIN_AUDIENCE, default runwarden-registry). No secret is printed. Both tokens go to curl through stdin, never on a command line.
# Exit 0 only when OUTFILE holds a credential. Installed beside the shim as ROOT/bin/registry-credential.sh. Not hashed by any key(): see oras-replica.sh.
set -u
OUT=${1:?usage: registry-credential.sh OUTFILE}
fail() { echo "registry-credential: $*" >&2; exit 1; }
for v in RUNWARDEN_RELEASE_LOGIN_URL ACTIONS_ID_TOKEN_REQUEST_URL ACTIONS_ID_TOKEN_REQUEST_TOKEN; do
  eval "[ -n \"\${$v:-}\" ]" || fail "$v is not set"
done
command -v curl >/dev/null 2>&1 || fail "curl is not installed"
command -v python3 >/dev/null 2>&1 || fail "python3 is not installed"
umask 077
# curl config lines for stdin: a quoted value, with backslash and quote escaped
q() { printf %s "$1" | sed 's/[\\"]/\\&/g'; }
enc=$(printf %s "${RUNWARDEN_RELEASE_LOGIN_AUDIENCE:-runwarden-registry}" | python3 -I -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.stdin.read(), safe=""))') || fail "cannot encode the audience"
reply=$(printf 'header = "Authorization: bearer %s"\n' "$(q "$ACTIONS_ID_TOKEN_REQUEST_TOKEN")" \
  | curl -K - --silent --show-error --fail --max-time 30 "${ACTIONS_ID_TOKEN_REQUEST_URL}&audience=${enc}" 2>/dev/null) || fail "GitHub did not give an OIDC token"
token=$(printf %s "$reply" | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["value"])' 2>/dev/null) && [ -n "$token" ] || fail "the answer of GitHub holds no token"
D=$(mktemp -d "${CI_SCRATCH:-${TMPDIR:-/tmp}}/registry-credential.XXXXXX") || fail "cannot make a temporary folder"
trap 'rm -rf "$D"' EXIT
# A refused connection (000) or a 5xx answer is tried again, waiting as long as Retry-After says (at most 30 s). Every other answer is final.
status=000
for attempt in 1 2 3 4 5 6; do
  status=$(printf 'header = "Authorization: Bearer %s"\n' "$(q "$token")" \
    | curl -K - --silent --show-error --max-time 30 --request POST --dump-header "$D/headers" --output "$D/body" --write-out '%{http_code}' "$RUNWARDEN_RELEASE_LOGIN_URL" 2>/dev/null) || status=000
  case $status in
    000 | 5??)
      if [ "$attempt" -lt 6 ]; then
        wait=$((attempt * 3))
        after=$(sed -n 's/^[Rr]etry-[Aa]fter:[[:space:]]*\([0-9]\{1,\}\).*/\1/p' "$D/headers" 2>/dev/null | tail -n 1)
        if [ -n "$after" ] && [ "$after" -gt "$wait" ]; then wait=$after; fi
        [ "$wait" -gt 30 ] && wait=30
        sleep "$wait"
      fi
      ;;
    *) break ;;
  esac
done
[ "$status" = 200 ] || fail "Runwarden refused the release login (HTTP $status)"
python3 -I - "$D/body" "$OUT" <<'PY' || fail "the answer of Runwarden holds no usable credential"
import json, os, sys
d = json.load(open(sys.argv[1]))
u, p = d["username"], d["password"]
if not u or not p or any(c in u + p for c in "\r\n"):
    sys.exit(1)
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(u + "\n" + p + "\n")
PY
