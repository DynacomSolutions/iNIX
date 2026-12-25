# xcodeproj-orphan-xcconfig

A hand-written iOS project. Its `baseConfigurationReference` names a `PBXFileReference` that no group lists.
The `to_pif.py` self-test checks that it resolves from the project folder, and that a missing file is refused.
