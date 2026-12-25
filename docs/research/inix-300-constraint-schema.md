# INIX-300: launch and library constraint plists against Apple's schema

Row 3.INIX-300. Date 2026-10-22. Result: **done for every key, type, operator and category that Apple's own validator answered on; one gap (entitlement queries).** Apple's verdict comes from `codesign` on `mac-vm-apple` (macOS 26.0 build 25A354, Xcode 26.0). The stand-in `scripts/swiftbuild/standins/codesign.py` now refuses the plists that Apple refuses, and for every plist both accept it writes the same DER bytes.

## 1. How Apple was asked

Xcode 26.0 `codesign` has two readers for this, found with `codesign --help` and its man page (`docs/research/inix-300-constraints.log`):

- `codesign --validate-constraint PATH` checks a plist as a Launch-category constraint and prints the first error of Apple's lightweight-code-requirement (LWCR) validator. It always exits 0 on a rejected plist, so the run reads the message.
- `codesign -s - --enforce-constraint-validity --launch-constraint-self|parent|responsible|--library-constraint PATH` checks Launch or Library category and fails (exit 1) on an invalid plist. Without the option, Apple only prints a warning and signs anyway (so that constraints for a newer macOS can be set); the DER blob is the same either way.

`codesign -d` shows that a constraint exists but not its content (3.INIX-298); no option prints the content back, so the DER comparison is on the blob Apple writes with `--detached`. `csops` and `amfid` were not needed.

The workflow `codesign-verify-inix-300.yml` runs `scripts/signing/vm_codesign_constraints.sh`, which takes every plist of `scripts/signing/constraint_cases.py` (139 signing cases and 91 validate-only probes of key names, operators and query shapes) and records, per plist, Apple's verdict as launch and library constraint and the DER blob. Run 39698847643 (log `docs/research/inix-300-constraints.log`) gave 230 cases and 369 verdicts. `scripts/signing/constraint_oracle.py` turns the log into `scripts/swiftbuild/standins/constraint-oracle.json`. Self, parent and responsible behaved the same in a 166-case run, so later runs only used self and library.

## 2. What Apple accepts (macOS 26.0)

- Known keys. bool: `apple-internal`, `is-sip-protected`, `on-system-volume`, `on-authorized-authapfs-volume`, `is-main-binary`, `is-init-proc`. int: `validation-category`, `launch-type`, `platform`. string: `signing-identifier`, `team-identifier`. data: `cdhash` (any length). `entitlements`: a dict. A number is accepted for a bool key and the other way round (also a real); a string for them is not. Any other key is `Unknown Key`; so are 24 other plausible names probed (`platform-binary`, `is-platform-binary`, `entitlement`, `parent-process`, `signing-id` and so on).
- Library constraints do not take `is-init-proc`, `launch-type`, `platform` or `entitlements` (`Key not supported for the specified category`, also inside `$optional`). Launch, parent and responsible constraints take all.
- Operators. `$or` and `$and` hold a non-empty dict, at most 4 deep (the fifth is `Constraint is too deeply nested`). `$optional` holds a dict (empty is fine) and makes keys that this macOS does not know pass, while known keys inside are still checked for type and category; it cannot nest in itself and cannot hold `$or` or `$and`, but `$or` can hold it. A string, int or data key takes `{"$in": [...]}` with elements of its own type (an empty array passes); an int key also takes one of `{"$lt": n}` or `{"$gt": n}`. Bool keys take no operator; `$eq`, `$ne`, `$ge`, `$le`, `$not` are unknown; `$in` next to another key is `Too many keys`.
- An empty dict, at the top or inside `$or`/`$and`, is refused (`Dictionary does not specify any constraints`). An array or string at the root is `Error reading constraint`. The `{ccat, comp, reqs, vers}` wrapper that rcodesign writes is not valid input.
- `entitlements`: `{}` and `{"$query": []}` pass. Any other key is `Unexpected key`. 48 shapes of a non-empty `$query` (tuples of strings, dicts, bools, ints and so on) all failed (a tuple of one bool or int reports `Code=0 Success` and still fails validation); the grammar of a query tuple is not recoverable from the error text. This is the gap (section 4).

## 3. The stand-in

`constraints.py` (installed next to `codesign.py` by `make_developer_dir.py`) holds these rules. `codesign.py` calls it for each constraint option: it refuses with Apple's wording, for example `--launch-constraint-self f.plist: Apple's constraint validation refuses it: Unknown Key, Context: no-such-key`. It behaves like `--enforce-constraint-validity`; for a key of a newer macOS the plist must wrap it in `$optional`, as with Apple. rcodesign 0.29.0 cannot write data or real values, so `cdhash` and non-integer numbers (which Apple accepts) get their own refusal saying so.

`selftest300.py` (manifest id `swiftbuild-standins-selftest300`) compares `constraints.validate` with all 369 Apple verdicts: 0 differ. With `INIX_RCODESIGN` it signs every case that both accept and compares slot 8 with Apple's blob: 64 of 64 equal byte for byte. rcodesign's wrapper `{ccat: 0, comp: 1, reqs: <plist>, vers: 1}` is the same for self, parent, responsible and library, as Apple's.

`selftest166.py` got loud-failure cases (unknown key, launch-only key in a library constraint); its old library fixtures used `is-init-proc`, which Apple refuses in a library constraint. The signing suite no longer lists the `constraint-schema` gap; its plists were already valid.

## 4. Not done

Update (3.INIX-393, 3.INIX-394, `inix-393-constraints-and-der.md`): the first two bullets below are closed; the query grammar and the data and real encodings are in the stand-in.

- Entitlement queries (`entitlements: {"$query": [...]}` with content) are refused in full, which is stricter than Apple is likely to be. Follow-up row: find the tuple grammar (CoreEntitlements query opcodes) and extend `constraints.py` and the oracle.
- Data (`cdhash`) and real values pass Apple but not the stand-in (rcodesign cannot encode them). Writing the constraint DER without rcodesign would lift it.
- Apple's verdict is for macOS 26.0. A newer macOS knows more keys; the oracle must be refreshed then (`vm_codesign_constraints.sh`, `constraint_oracle.py`).
- No run-time check: whether amfid or launchd enforces a constraint is 8.INIX-041.

## 5. Reproduce

```
python3 -I scripts/swiftbuild/standins/selftest300.py            # offline; INIX_RCODESIGN=<rcodesign> adds the DER comparison
gh workflow run codesign-verify-inix-300.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
python3 -I scripts/signing/constraint_oracle.py LOG scripts/swiftbuild/standins/constraint-oracle.json
```
