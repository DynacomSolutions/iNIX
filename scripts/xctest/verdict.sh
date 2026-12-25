# 2.INIX-539: sourced by the oracle scripts. `verdict LABEL XCODEBUILD_EXIT LOG` prints a VERDICT line and sets V_FAIL=1 on a failure, so the script can `exit $V_FAIL`
# and a green workflow run means a pass. A pass needs exit 0, `** TEST EXECUTE SUCCEEDED **`, no `TEST EXECUTE FAILED`, and at least one test that ran
# (XCTest `Executed N tests` with N above 0, or a Swift Testing `Test run with N tests`), so a bundle that loads and runs nothing is not a pass.
V_FAIL=0
verdict() {
  if [ "$2" = 0 ] && grep -q "TEST EXECUTE SUCCEEDED" "$3" && ! grep -q "TEST EXECUTE FAILED" "$3" && grep -qE "Executed [1-9][0-9]* tests?,|Test run with [1-9][0-9]* tests?" "$3"; then
    echo "VERDICT $1 PASS"
  else
    echo "VERDICT $1 FAIL (xcodebuild exit $2)"; V_FAIL=1
  fi
}
