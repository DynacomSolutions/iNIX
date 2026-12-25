Mac oracle captures for 9.INIX-702 (Linux `xcodebuild -exportArchive` refusals, second set). Taken from 9.INIX-700's oracle runs on branch `inix-700-oracle` (`scripts/bundle/vm_export_700.py`, dispatched through `xctest-oracle.yml`):

- `xcode-26.0-*`: run 42104218344, `mac-vm-apple`, Xcode 26.0. `xcode-27.0-*`: run 42104224305, `[apple-builder, apple-xcode27]`, Xcode 27.0 (27A266a).
- `*-archives.tgz`: three archives Xcode made unsigned, with `ApplicationProperties.Team` then set to the throwaway team `TESTTEAM01` by `plutil -replace`: `T-unsigned` (Throwaway, `dev.inix.throwaway`), `T-nostrip` (the same with `STRIP_INSTALLED_PRODUCT=NO`) and `E-unsigned` (ExtensionHost with its `HostWidget.appex`). `dSYMs/` is left out; nothing else is changed.
- `*-refusals.txt`: the eight ExportOptions plists and xcodebuild's exact output and exit code, one block per export. Sanitised: xcodebuild's timestamped NSLog lines (`IDEDistributionLogging` bundle path, `DVTProvisioningProfileManager: Failed to load profile ... Profile is missing the required UUID property.` for each throwaway profile), which carry runner paths, are dropped, as is the blank line the job printed after each plist.

The job's throwaway identities and profiles (team TESTTEAM01, a CA made on the runner) were not trusted or loaded by Xcode, so every export refused. No key, certificate or profile is committed here.

Checked by `python3 -I scripts/bundle/export702.py refusals` (cell `bundle-export702-refusals`).
