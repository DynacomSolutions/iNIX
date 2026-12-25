# 14.INIX-807: gen.py TBD IOSURF_M OUT.S: for each IOSurface function that the SDK's IOSurface.tbd exports and iosurf.m does not interpose, a
# trampoline that logs the name once (inix_iosurf_seen) and branches to Apple's function, plus its __interpose entry. Data symbols are left out.
import re, sys
tbd, src, out = sys.argv[1:4]
names = sorted(set(n for n in re.findall(r"'?_(IOSurface[A-Za-z0-9_]+)'?", open(tbd).read()) if not n.startswith("IOSurfaceProperty")))
done = set("IOSurface" + n for n in re.findall(r"\bI\(([A-Za-z]+)\)", open(src).read()) if n != "f")
names = [n for n in names if n not in done]
o = [".text", ".p2align 2"]
for i, n in enumerate(names):
    o += ["_fwd_%s:" % n, "sub sp, sp, #160", "stp x0, x1, [sp]", "stp x2, x3, [sp, #16]", "stp x4, x5, [sp, #32]", "stp x6, x7, [sp, #48]",
          "stp d0, d1, [sp, #64]", "stp d2, d3, [sp, #80]", "stp d4, d5, [sp, #96]", "stp d6, d7, [sp, #112]", "stp x8, x30, [sp, #128]",
          "stp x29, x30, [sp, #144]", "add x29, sp, #144", "mov x0, #%d" % i, "bl _inix_iosurf_seen",
          "ldp x0, x1, [sp]", "ldp x2, x3, [sp, #16]", "ldp x4, x5, [sp, #32]", "ldp x6, x7, [sp, #48]", "ldp d0, d1, [sp, #64]",
          "ldp d2, d3, [sp, #80]", "ldp d4, d5, [sp, #96]", "ldp d6, d7, [sp, #112]", "ldr x8, [sp, #128]", "ldp x29, x30, [sp, #144]",
          "add sp, sp, #160", "adrp x16, _%s@GOTPAGE" % n, "ldr x16, [x16, _%s@GOTPAGEOFF]" % n, "br x16"]
o += [".section __DATA,__interpose", ".p2align 3"] + sum([[".quad _fwd_%s" % n, ".quad _%s" % n] for n in names], [])
o += [".section __DATA,__const", ".p2align 3", ".globl _inix_iosurf_names", "_inix_iosurf_names:"] + [".quad L_n%d" % i for i in range(len(names))]
o += [".globl _inix_iosurf_count", "_inix_iosurf_count: .long %d" % len(names)]
o += [".section __TEXT,__cstring"] + ['L_n%d: .asciz "%s"' % (i, n) for i, n in enumerate(names)]
open(out, "w").write("\n".join(o) + "\n")
