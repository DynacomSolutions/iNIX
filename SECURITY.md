# Security Policy

## Reporting a Vulnerability

Do not open a public GitHub issue for security vulnerabilities.

Report security issues privately through GitHub Security Advisories for this repository:

- [Report a vulnerability on GitHub](https://github.com/DynacomSolutions/iNIX/security/advisories/new)

Include the following details in your report:

- Affected component, file path, or command
- Clear reproduction steps or a minimal proof of concept
- Expected behaviour and observed impact
- Any suggested mitigation or patch

## Response Timeline

The maintainers follow this disclosure timeline:

- Acknowledgement of receipt within 3 business days
- Initial triage and severity assessment within 7 calendar days
- Status updates at least every 14 calendar days until resolution
- Coordinated public disclosure after a fix is released

## Supported Versions

Security fixes apply to the latest release and the `main` branch.

| Version | Supported |
| --- | --- |
| Latest release | Yes |
| `main` branch | Yes |
| Older releases | No |

## Scope

Security reports are in scope for:

- The `inix` CLI, standalone installer (`scripts/install.sh`), and release artefacts
- Build, test, and packaging helpers maintained in this repository
- Code signing, notarisation, and archive verification helpers
- The bubblewrap sandbox around project builds (`scripts/xcodeproj-ingest/sandbox.sh`): network access, or writes outside the build folder, from a sandboxed build
- Clean-room policy violations, such as accidental inclusion of proprietary third-party binaries, SDK headers, or credentials

### What is not a security boundary

- `dxrun` runs a macOS or simulator program with the rights of the user who starts it. A path that the Darwin root does not hold is read from the host. It is a compatibility layer, not a sandbox: run only programs you trust, or use a container or virtual machine.
- `inix-xcodebuild` prints a warning and builds without a sandbox when bubblewrap cannot start, for example in a container without user namespaces. The scripts of the project then run with your rights.
- `inix run` mounts the workspace read-write.

Out of scope:

- Vulnerabilities in third-party operating systems, Apple SDKs, or upstream toolchains that are not introduced by iNIX
- Denial-of-service reports that require untrusted local root access on the host machine
