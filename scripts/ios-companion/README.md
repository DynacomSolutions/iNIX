# iOS companion release inputs

The iOS companion release runs on an Ubuntu GitHub-hosted runner with a pinned Swift toolchain and Darwin Swift SDK bundle. It creates unsigned arm64 IPA archives. The USB bootstrap signs each archive with a device-specific free Personal Team certificate and provisioning profile.
