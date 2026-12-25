#!/usr/bin/env python3
"""Resolve and validate the manual dispatch contract for mac-parity-regression.yml.

Legacy Mac-only workflows (runtime-sim.yml, xctest-oracle.yml,
codesign-verify-inix-267.yml) and native Mac refresh jobs are retired.
mac-parity-regression.yml compares iNIX on Linux against committed Mac pins.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

VALID_MAC_RUNNERS = ("xcode26", "xcode27")
RETIRED_WORKFLOWS = (
    "runtime-sim.yml",
    "xctest-oracle.yml",
    "codesign-verify-inix-267.yml",
)


class ContractError(ValueError):
    pass


def mac_parity_route(values):
    mac_runner = (values.get("mac_runner") or "xcode26").strip()
    if mac_runner not in VALID_MAC_RUNNERS:
        raise ContractError(
            f"mac_runner must be one of {', '.join(VALID_MAC_RUNNERS)}, got {mac_runner!r}"
        )
    ref = values.get("ref") or ""
    if any(ch.isspace() for ch in ref):
        raise ContractError(f"ref must not contain whitespace, got {ref!r}")
    return mac_runner


def _values_from_env():
    return {
        "mac_runner": os.environ.get("INPUT_MAC_RUNNER", "xcode26"),
        "ref": os.environ.get("INPUT_REF", ""),
    }


def _write_output(mac_runner):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as output:
            output.write(f"mac_runner={mac_runner}\n")


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _workflow_text(name):
    with open(os.path.join(_repo_root(), ".github", "workflows", name), encoding="utf-8") as source:
        return source.read()


def _job_block(text, job):
    start = text.index(f"\n  {job}:")
    match = re.search(r"\n  [A-Za-z0-9_-]+:", text[start + 1:])
    end = start + 1 + match.start() if match else len(text)
    return text[start:end]


def selftest():
    assert mac_parity_route({"mac_runner": "xcode26", "ref": ""}) == "xcode26"
    assert mac_parity_route({"mac_runner": "xcode27", "ref": "main"}) == "xcode27"
    assert mac_parity_route({}) == "xcode26"

    for bad_runner in ("auto", "linux", "macos-latest"):
        try:
            mac_parity_route({"mac_runner": bad_runner})
        except ContractError:
            pass
        else:
            raise AssertionError(f"accepted invalid mac_runner {bad_runner!r}")

    try:
        mac_parity_route({"mac_runner": "xcode26", "ref": "bad ref"})
    except ContractError:
        pass
    else:
        raise AssertionError("accepted whitespace in ref")

    # Retired workflows must not exist.
    wf_dir = os.path.join(_repo_root(), ".github", "workflows")
    for retired in RETIRED_WORKFLOWS:
        assert not os.path.exists(os.path.join(wf_dir, retired)), f"retired workflow still present: {retired}"

    # Verify mac-parity-regression.yml contract.
    parity_wf = _workflow_text("mac-parity-regression.yml")
    assert "workflow_dispatch:" in parity_wf
    assert not re.search(r"^  (pull_request|push|schedule):", parity_wf, re.M), "must be workflow_dispatch only"
    for removed in (
        "refresh_reference",
        "pingapp_reference",
        "mac-regression:",
        "mac-regression-xcode27:",
        "rw-apple-build",
        "rw-apple-xcode27",
    ):
        assert removed not in parity_wf, f"retired Mac token still present: {removed}"
    dispatch_job = _job_block(parity_wf, "dispatch_contract")
    assert "runs-on: k3s-runners" in dispatch_job
    assert "ref: ${{ inputs.ref }}" not in dispatch_job
    inix_job = _job_block(parity_wf, "inix-regression")
    assert "ref: ${{ inputs.ref }}" in inix_job
    assert "uses: ./candidate/.github/actions/setup" in inix_job
    assert "runs-on: k3s-runners" in inix_job
    assert inix_job.index("check-reference") < inix_job.index("actions/setup")
    compare_job = _job_block(parity_wf, "parity-compare")
    assert "needs: [dispatch_contract, inix-regression]" in compare_job
    assert "if: ${{ !cancelled() }}" in compare_job
    assert "runs-on: k3s-runners" in compare_job
    assert "ref: ${{ inputs.ref }}" not in compare_job
    assert 'compare --inix "$INIX_JSON" --mac-runner "$MAC_RUNNER"' in compare_job

    # Execute the real lane gate for valid and failed/skipped selections.
    step = compare_job.split("        run: |\n", 1)[1].split("\n      - ", 1)[0]
    for dispatch, linux, expected in (
        ("success", "success", 0),
        ("success", "failure", 1),
        ("success", "skipped", 1),
        ("failure", "skipped", 1),
    ):
        env = os.environ | dict(DISPATCH_RESULT=dispatch, INIX_RESULT=linux)
        result = subprocess.run(["bash", "-c", step], env=env, capture_output=True, text=True)
        assert result.returncode == expected, result

    with tempfile.NamedTemporaryFile("w+", encoding="utf-8") as output:
        env = os.environ.copy()
        env.update(
            INPUT_MAC_RUNNER="xcode27",
            INPUT_REF="main",
            GITHUB_OUTPUT=output.name,
        )
        result = subprocess.run(
            [sys.executable, "-I", os.path.abspath(__file__), "mac-parity"],
            cwd=_repo_root(),
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0 and "dispatch mac_runner: xcode27" in result.stdout, result
        output.seek(0)
        assert output.read() == "mac_runner=xcode27\n"

    print("dispatch contract selftest: ok")


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("workflow", nargs="?", default="mac-parity", choices=("mac-parity",))
    parser.add_argument("--selftest", "--self-test", dest="selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    try:
        mac_runner = mac_parity_route(_values_from_env())
    except ContractError as error:
        print(f"dispatch contract: {error}", file=sys.stderr)
        return 2
    print(f"dispatch mac_runner: {mac_runner} (pinned comparison)")
    _write_output(mac_runner)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
