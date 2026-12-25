# 10.INIX-945: Mach port names kept by ended threads (26 Nov 2026)

Fixture: scripts/darwinuser/fixtures/portnames945.c (100 rounds per kind). The probe allocates a receive right and reads its name index: the lowest free entry of dxrun's port table (65536 entries).

## dxrun of origin/main (fixture exit 1)
```
dispatch: 100 rounds, table index before 14 after 16
port: 100 rounds, table index before 16 after 16
sendright: 100 rounds, table index before 16 after 16
thread: 100 rounds, table index before 16 after 116
portnames945: LEAK thread
detached: 100 rounds, table index before 116 after 216
portnames945: LEAK detached
fork: 20 rounds, table index before 216 after 216
spawn: 20 rounds, table index before 216 after 216
rc=1
```

## dxrun with the fix (exit 0)
```
dispatch: 100 rounds, table index before 14 after 15
port: 100 rounds, table index before 15 after 15
sendright: 100 rounds, table index before 15 after 15
thread: 100 rounds, table index before 15 after 15
detached: 100 rounds, table index before 15 after 15
fork: 20 rounds, table index before 15 after 15
spawn: 20 rounds, table index before 15 after 15
portnames945: ok
rc=0
```

## dxrun with the fix, in a private darwin session (broker and lshost running; exit 0)
```
dispatch: 100 rounds, table index before 15 after 16
port: 100 rounds, table index before 16 after 16
sendright: 100 rounds, table index before 16 after 16
thread: 100 rounds, table index before 16 after 16
detached: 100 rounds, table index before 16 after 16
fork: 20 rounds, table index before 16 after 16
spawn: 20 rounds, table index before 16 after 16
portnames945: ok
rc=0
```

Cause: dx_bsdthread_terminate (thread.c) read the thread's kernel port name (kport) and ignored it, so each thread kept one entry (P_THREAD) for the life of the process. Since 4.INIX-596 (the first dxrun commit), so it does not come from the fork fix of 10.INIX-931; that fix only let long forkrace runs live long enough to see it (case 6 of forkrace creates and joins threads in a loop). The leaked right is a send right (thread port, srefs 1) in the process's own table; the broker and lshost hold no names for it.
Fix: dx_thread_port_gone (mach.c) drops that send right when the thread ends; the entry is freed, or becomes a dead name while another holder keeps a right.
