# INIX-393 and INIX-394: entitlement query grammar and constraint DER for data and reals

Rows 3.INIX-393 and 3.INIX-394, delivered together. Date 2026-10-22. Apple: `codesign` on `mac-vm-apple` (macOS 26.0 build 25A354, Xcode 26.0). Logs: `inix-393-constraints.log` (full run, 284 cases, run 39714801010), `inix-393-apple-own-and-query.log` (Apple's own constraints and the tuple search, runs 39713540972 and 39713881328).

## 1. Query grammar (393)

Search: `scripts/signing/vm_constraint_query.py` fed 460 plists to `codesign --validate-constraint`. Result: a query is an array of tuples `[OPCODE, ARGUMENT]`.

- OPCODE: a number. Ints 0 to 39, -1, 1000, 2**40, true, false and a real (1.5, cut to an int) are all accepted; the validator does not check the opcode against a list. A string, data, array or dict is `Unexpected Type` (also when the tuple has the wrong length).
- ARGUMENT: any plist value (string, int, bool, data, real, array, dict, empty ones, nested). A date validates but `codesign` fails when it signs (`Code=2 (null)`), so it is refused here.
- A tuple of 0 or 1 elements reports `Code=0 Success` and fails; 3 or more is `Too many elements in array`. This explains the 3.INIX-300 gap: its tuples were all strings or one element.
- Several tuples are fine, in order, duplicates too. `$query` may sit with other keys, inside `$or` and inside `$optional`; it is launch only. `$query` next to another `entitlements` key is `Too many keys for dictionary`.
- Apple's own launch constraints (9 distinct blobs in /System and /usr: `devicerecoverytool`, `gputoolsserviced`, `MCXCompositor`, `modelmanagerdump`, `transparency-sysdiagnose`, `rmdinspect`, `SSFileCopyReceiver`) use `signing-identifier`, `validation-category`, `launch-type`, `$or`, `$and`, `$in`, `apple-internal`, `developer-mode` and `is-init-proc`. None uses `entitlements`, so there is no Apple-made example of a query tuple. Two things in them that the stand-in still refuses although Apple's validator takes them: the key `developer-mode` (a bool; `{"developer-mode": true}` validates) and the operator `$or-array` (`{"$or-array": []}` validates; with a list of dicts it says `Unexpected type for key`, so its element shape is not yet known). Both are outside these rows: follow-up INIX-404 (done: `inix-404-constraint-arrays.md`; the element is a `[name, dict]` tuple).
- What an opcode means at run time is not known, so none is documented.

## 2. DER of data and reals (394)

`constraints.der()` writes the blob `0xfade8181 | length | DER{ccat, comp, reqs, vers}`: data is an OCTET STRING (0x04); a real is cut towards zero to a 64-bit integer (2.7 gives 2, -1.5 gives -1, nan 0, +-inf and 1e30 saturate); an integer from 2**63 up wraps to 64 bits; dictionary keys are sorted by bytes at every depth; tuples and arrays are SEQUENCEs. `selftest300.py` compares `der()` for all 188 accepted cases with Apple's bytes: 188 of 188 equal, with no rcodesign.

rcodesign 0.29.0 cannot be patched here (no source build), so `codesign.py` signs a placeholder (data as a string of the same length) and `constraints.patch()` replaces the blob and rewrites the special-slot hash in every CodeDirectory. With `INIX_RCODESIGN`, the signed files equal Apple's slot 8: 114 of 114.

## 3. Not done

- Apple's reading of an opcode (what the query tests at run time) is unknown; no Apple binary here carries a query.
- `derq.py` (entitlements DER) still encodes -2**63 in 9 bytes (Apple's constraint encoder writes 8); entitlement values that large are not used, left alone.
- The oracle is macOS 26.0 only.

## 4. Reproduce

```
python3 -I scripts/swiftbuild/standins/selftest300.py        # INIX_RCODESIGN=<rcodesign> adds the signed-file comparison
gh workflow run codesign-verify-inix-300.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>   # then constraint_oracle.py
gh workflow run codesign-verify-inix-393.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
```
