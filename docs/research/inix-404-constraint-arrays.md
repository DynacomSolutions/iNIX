# INIX-404: `developer-mode`, `$or-array` and `$and-array` in the constraint stand-in

Row 3.INIX-404. Date 2026-10-22. Apple: `codesign` on `mac-vm-apple` (macOS 26.0, Xcode 26.0). `codesign-verify-inix-404.yml` (run 39729034956, log `inix-404-arrays.log`: 822 plists, 140 key probes) and `codesign-verify-inix-300.yml` (run 39728173147, log `inix-404-constraints.log`: the 3.INIX-300 cases plus 41 new ones, with Apple's DER). Tools: `scripts/signing/vm_constraint_array.py` (the probes), `constraint_oracle.py --probes`, `constraints.py`, `selftest300.py`.

## 1. Method

`vm_constraint_array.py` asks Apple for three verdicts per plist: `codesign --validate-constraint` (Launch), signing a copy of `/usr/bin/true` with `--enforce-constraint-validity --launch-constraint-self`, and the same with `--library-constraint`. Six rounds of probes: the element shape of `$or-array` (from the DER of Apple's own `rmdinspect` and `SSFileCopyReceiver` constraints, 3.INIX-393: an array of `[name, dict]` pairs, which the plist form `[["$and", {...}], ...]` reproduces), nesting, operators, `developer-mode` with every value type, sub-keys of the new `code-signing-flags` key, and key names read from the validator's table in the dyld cache (strings next to `validation-category` and `launch-type`; 54 candidates, 20 known to the validator, 10 of them new). `constraint_oracle.py --probes` merges the probes into `constraint-oracle.json` as cases `a404:N` that carry their plist (912 in total), so `selftest300.py` checks them like the 3.INIX-300 ones, in the Launch and Library category.

## 2. What Apple accepts

- **`developer-mode`** is a bool key like `apple-internal`: `true`, `false`, and a number whose integer part is 0 or 1 (`1.5` too; `2`, `-1` are refused), not a string, data, list, dict or any operator; allowed in Library constraints, inside `$or`, `$and`, `$optional`.
- **`$or-array` / `$and-array`** (same rules): a list of tuples; each tuple is `[]`, `[NAME]` or `[NAME, DICT]` with NAME `"$and"`, `"$or"` or `"$optional"`, DICT a non-empty constraint dictionary (empty is `Dictionary does not specify any constraints`, but `$optional` takes `{}`); `[]` and `[NAME]` pass. A dict element (`[{"signing-identifier": "a"}]`, the 3.INIX-393 attempt) is `Unexpected type for key`; a string NAME that is a key or another operator (`signing-identifier`, `$in`, `$query`) is `Unexpected key`, any other name `Unknown Key`; 3 elements `Too many elements in array`; a non-string NAME `Unexpected Type`. The empty array passes. The operator is allowed next to other keys, inside `$or`/`$and`, inside the DICT of another array tuple, inside tuples of `$optional`, but not inside `$optional` itself and not as the operator dict of a key (`Sub dictionary violated a precondition`).
- Nesting: a tuple counts as one level like `$or`/`$and` (a fifth is `Constraint is too deeply nested`). Beyond Apple's validator, **signing** fails (`LWCRError Code=2 "(null)"`, while `--validate-constraint` says nothing) when the plist nests more than 11 containers (dicts and lists, root counted): 11 signs, 12 fails, in 757 probes with no exception. Four nested arrays are 13 deep. Entitlement query arguments (3.INIX-393) obey the same limit.
- Launch-only keys inside a tuple of a Library constraint are refused as for any key (`Key not supported for the specified category`).
- More keys: bool `sip-enabled`, `in-tc-with-constraint-category`, `is-kernel-proc` (launch only), `platform-identifier-for-current-process` and `team-identifier-for-current-process` (library only); int `platform-identifier` (operators as `validation-category`); string `os-environment`; data `info-plist-hash` (launch only); `code-signing-flags`: a dict whose own keys are unknown (46 names tried, from `$in`, `hard`, `runtime`, `restrict` to `cs-kill`), so only `{}` and `{"$optional": {}}` pass.

## 3. The stand-in

`constraints.py` has the new keys, `developer-mode`, the two array operators, the plist depth limit, and the bool rule for numbers (integer part 0 or 1). `selftest300.py`: 2383 verdicts (912 probe plists of this row) compared, 0 differ; 228 of 228 DER blobs written by `der()` equal Apple's (no rcodesign); with `INIX_RCODESIGN`, 140 of 140 signed files equal Apple's slot 8. `selftest166.py` signs `developer-mode` and array constraints through the stand-in and checks that the refused ones fail with Apple's wording.

## 4. Not done

- A non-empty `$optional` inside `code-signing-flags`, and any real sub-key of it: none of the 46 names was accepted, so the dict is documented only as empty.
- Keys of a newer macOS: the oracle is macOS 26.0 only (as in 3.INIX-300).
- No run-time check: what `developer-mode` or an array means to amfid is 8.INIX-041.

## 5. Reproduce

```
python3 -I scripts/swiftbuild/standins/selftest300.py          # INIX_RCODESIGN=<rcodesign> adds the signed-file comparison
gh workflow run codesign-verify-inix-404.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
python3 -I scripts/signing/constraint_oracle.py --probes LOG scripts/swiftbuild/standins/constraint-oracle.json
gh workflow run codesign-verify-inix-300.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
```
