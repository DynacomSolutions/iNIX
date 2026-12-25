# Keyboard input stalls the TouchProbe main thread under dxrun (14.INIX-936)

Lane `siminput` sends two keys to TouchProbe and wants the text field to show "ab". Before the fix, the keys reached backboardd (4 key messages) but the field stayed empty.
The app stopped logging its 2 s tick after the second tap on the field. This note records why, so that the next person knows why TouchProbe has a no-op callback.

## Evidence

CI run 47610934406 (job `sample consumer (siminput)`) ran a stack sampler in TouchProbe. It signalled the main thread once a second and printed the stack.
The sampler gave 223 stacks (samples 119 to 341). Over that time the main run loop was silent for 79 s to 341 s. It stayed at activity 4 (before sources) in `kCFRunLoopDefaultMode`.

| Frame (in the 30 innermost frames) | Stacks that hold it |
|---|---|
| `-[UISystemKeyboardDockController updateDockItemsVisibilityWithCustomDictationAction:]` | 186 of 223 |
| `-[UIDictationController dictationConnnectionDidChangeAvailability:]` | 126 of 223 |
| `-[AFDictationConnection dictationIsAvailableForLanguage:synchronous:]` | 107 of 223 |
| `_dispatch_main_queue_drain` | 48 of 223 |

## The loop

1. The keyboard dock updates its items (`updateDockItemsVisibility`) and asks if dictation is enabled for the input mode (`isDictationLanguageEnabled:`).
2. `-[UIDictationConnection dictationIsAvailableForLanguage:]` asks `AFDictationConnection`, which calls `dispatch_async` on the main queue.
3. That block runs `_tellSpeechDelegateAvailabilityChanged`. UIKit calls `-[UIDictationConnection dictationConnnectionDidChangeAvailability:]` (the name has three letters n).
4. UIKit posts a notification (`-[UIDictationController postNotificationName:userInfo:]`). The dock observes it and goes to step 1.

Under dxrun no speech service answers, so every query reports a change. The Mac run did not show this stall (not measured: we know only that its field filled). Here the main queue never becomes empty.
The run loop does not return to its sources, so it does not read the HID key events. The empty input view of the field does not help: the dock exists without the software keyboard.

## Fix

`touchprobe.m` replaces `-[UIDictationConnection dictationConnnectionDidChangeAvailability:]` with a no-op before `UIApplicationMain`. The method is private API. It is only in this test fixture.
The no-op, the empty input view and the other text field settings run only when the environment variable `INIX_TOUCHPROBE_NO_SPEECH` is set. `siminput_linux.sh` sets it (as `SIMCTL_CHILD_INIX_TOUCHPROBE_NO_SPEECH=1`). The Mac oracle scripts (`oracleinput812.sh`, `oracle937.sh`) leave it off, so their captures show the field as it was.
The dock asks once and the loop stops. CI run 47614718604 (head dbc3426b8) passed `siminput` with this fix: 30 touch and 4 key messages, field "ab", 60 of 60 Mac lines equal. A better fix is a speech service stand-in in dxrun that gives a stable answer. That needs a separate row.

## Known limits

- The `dxrun` memory share check (`DXRUN_MEMSHARE`) does not compare the protection of a sub-entry with the protection of its parent.
- A short `pread` of the parent descriptor in `mementry_make` ends the copy without an error, and the rest of the new entry stays zero.
- `hid936_selftest.py` checks the source text of its inputs for strings. It does not run `lshost`, `dxrun` or the lane.
