#!/usr/bin/env bash
set -euo pipefail
script="$(dirname "$0")/verify_layer_a_device.sh"
for flag in --threshold-seconds --timeout-seconds --poll-interval-seconds; do
  for value in 18446744073709551616 18446744073709551617 00000001; do
    status=0
    output=$(bash "$script" --probe-json /dev/null "$flag" "$value" 2>&1) || status=$?
    [[ $status == 2 && "$output" == *"at most 7 digits"* ]] || {
      echo "Unexpected result for $flag $value ($status) $output" >&2
      exit 1
    }
  done
done
# A valid seven-digit input must reach the file check even with leading zeroes.
status=0
output=$(bash "$script" --probe-json /dev/null --threshold-seconds 0604500 --poll-interval 08 2>&1) || status=$?
[[ $status == 1 && "$output" == *"baseline JSON not found"* ]]
echo "Layer A argument checks passed."
