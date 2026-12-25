"""Apply the cumulative local dxrun hacks of the 15.812 measurement to a copy of scripts/darwinuser/dxrun. Not for commit.
usage: hack.py SRC_DXRUN_DIR DST_DXRUN_DIR N   (applies hacks 1..N)"""
import shutil, sys, os
src, dst, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
if os.path.exists(dst): shutil.rmtree(dst)
shutil.copytree(src, dst)
def sub(fn, old, new):
    p = os.path.join(dst, fn); s = open(p).read()
    assert old in s, (fn, old)
    open(p, 'w').write(s.replace(old, new, 1))
HACKS = []
def h(f): HACKS.append(f); return f
@h
def h1():  # thread_swap_exception_ports (MIG 3615): CoreCLR PAL calls it on every thread
    sub('mach.c', "    case 3617: case 3613: case 3611: reply_rc(reply, id, KERN_SUCCESS); return 0;",
"""    case 3615: { extern void dx_reply_raw(u32 reply, u32 id, u32 *msg, u32 size);
        u32 r[160]; memset(r, 0, sizeof r); r[0] = 0x80000000u; r[6] = 32; for (int i = 0; i < 32; i++) r[7 + 3 * i + 2] = (u32)MT_MOVE_SEND << 16; r[103] = 0; r[104] = 1; r[105] = 0;
        dx_reply_raw(reply, id, r, 106 * 4); return 0; }
    case 3617: case 3613: case 3611: reply_rc(reply, id, KERN_SUCCESS); return 0;""")
@h
def h2():  # sysctl kern.memorystatus_level: CoreCLR GC reads it for the memory load
    sub('misc.c', '    I("kern.willshutdown", 0, 0, 0);', '    I("kern.willshutdown", 0, 0, 0);\n    I("kern.memorystatus_level", 0, 0, 80);')
@h
def h3():  # proc_info PROC_PIDTASKALLINFO (flavor 2): proc_bsdinfo (136) + proc_taskinfo (96); .NET Process.StartTime reads it
    sub('bsd.c', "    if (callnum == 2 && (flavor == 1 || flavor == 2)) return 0;",
"""    if (callnum == 2 && flavor == 2 && bsz >= 232) { /* HACK 15.812 */
        u64 a3[6] = { 2, (u64)(i64)pid, 3, 0, buf, 136 };
        long r = do_proc_info(a3, ret);
        if (r < 0) return r;
        memset((void *)(buf + 136), 0, 96);
        *(u64 *)(buf + 136) = 1ul << 32; *(u64 *)(buf + 144) = 1ul << 28; *(u32 *)(buf + 136 + 84) = 4; /* pti_virtual_size, pti_resident_size, pti_threadnum */
        return 232;
    }
    if (callnum == 2 && (flavor == 1 || flavor == 2)) return 0;""")
for i in range(n): HACKS[i]()
