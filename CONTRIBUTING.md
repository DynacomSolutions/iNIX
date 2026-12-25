# Contributing to iNIX

Thank you for contributing to iNIX.
This document explains how to build, test, and submit changes to the repository.

## Development Setup

You need the following tools on Linux or macOS:

- Go (the version that `go.mod` declares)
- Python 3 (standard library only for offline checks)
- A POSIX shell (`sh`) and Git

## Building and Testing Locally

Run the Go build, static analysis, and unit tests from the repository root:

```sh
go build ./...
go vet ./...
go test -race ./...
```

Run shell syntax checks and offline Python self-tests:

```sh
sh -n scripts/install.sh
sh -n scripts/ci/switch-to-public-ci.sh
python3 -I scripts/ci/selftest_install_sh.py
python3 -I scripts/ci/selftest_public_ci.py
```

Run the hygiene check before you open a pull request:

```sh
python3 -I scripts/ci/check_oss_hygiene.py --tree
```

## Submitting Pull Requests

1. Create a focused branch from `main`.
2. Write atomic commits using Conventional Commits (for example, `feat(cli): ...`, `fix(ci): ...`, `docs: ...`).
3. Keep each pull request scoped to one clear change.
4. Run all local build, test, and hygiene checks before pushing.
5. Open a pull request against `main` with a clear summary and test results.

## Clean-Room Contribution Policy

iNIX is developed under strict clean-room rules.
Contributors must NOT submit any of the following material:

- Apple proprietary binaries, frameworks, dylibs, or simulator runtime images
- Apple SDK headers, private API definitions copied from Xcode, or `.tbd` stubs
- Disassembly dumps, decompiled output, or reverse-engineered proprietary listings of Apple binaries (a listing of code that iNIX compiled itself is allowed)
- Private keys, signing certificates, provisioning profiles, tokens, or credentials
- Internal hostnames, private container registry addresses, or private infrastructure references

Measurements are allowed when they come from running an Apple tool on your own input. Commit the script that made them, and add a row to "Measured Data" in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Pull requests that violate this policy will be rejected and their history will not be merged.

## Licensing

Contributions to this repository are licensed under the root [`LICENSE`](LICENSE) file unless a subdirectory states otherwise.

The following components are subject to GPL-2.0 terms:

- `scripts/darwinuser/qemu/patches/` (QEMU user-mode patches, GPL-2.0)
- `scripts/darwinuser/dxtrap/` (QEMU TCG plugin, GPL-2.0)

Ensure any contribution to those directories complies with GPL-2.0 and includes or preserves GPL-2.0 licence notices.

## Security

Do not report security vulnerabilities in public issues or pull requests.
Follow the private reporting process in [`SECURITY.md`](SECURITY.md).
