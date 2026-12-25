#!/bin/bash
# Print Apple's `csreq -b` output (hex) or error for every line of csreq-cases.txt (3.INIX-299). Runs on macOS only.
cd "$(dirname "$0")" || exit 1
n=0
while IFS= read -r line || [ -n "$line" ]; do
  [ -z "$line" ] && continue
  n=$((n + 1)); out=$(mktemp)
  if err=$(csreq -r="$line" -b "$out" 2>&1); then echo "CSREQ $n HEX $(xxd -p "$out" | tr -d '\n')"
  else echo "CSREQ $n ERR $(echo "$err" | head -1)"; fi
  echo "CSREQ $n TEXT $line"; rm -f "$out"
done < csreq-cases.txt
