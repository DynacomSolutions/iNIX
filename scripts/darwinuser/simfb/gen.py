# gen.py NAMES OUT.S: one arm64 trampoline per function name; each saves x0-x8, d0-d7 and lr, calls sfb_trace(regs, index), then reloads x0, x1, d0-d3.
import sys
names=[l.strip() for l in open(sys.argv[1]) if l.strip()]
o=['.text','.p2align 2']
for i,n in enumerate(names):
    o+=['.globl _%s'%n,'_%s:'%n,
        'sub sp, sp, #176','stp x0, x1, [sp, #0]','stp x2, x3, [sp, #16]','stp x4, x5, [sp, #32]','stp x6, x7, [sp, #48]',
        'stp d0, d1, [sp, #64]','stp d2, d3, [sp, #80]','stp d4, d5, [sp, #96]','stp d6, d7, [sp, #112]','stp x8, x30, [sp, #128]',
        'stp x29, x30, [sp, #144]','add x29, sp, #144','mov x0, sp','mov x1, #%d'%i,'bl _sfb_trace',
        'ldp x0, x1, [sp, #0]','ldp d0, d1, [sp, #64]','ldp d2, d3, [sp, #80]','ldp x29, x30, [sp, #144]','add sp, sp, #176','ret']
o+=['.section __DATA,__const','.p2align 3','.globl _sfb_names','_sfb_names:']+['.quad L_n%d'%i for i in range(len(names))]
o+=['.section __TEXT,__cstring']+['L_n%d: .asciz "%s"'%(i,n) for i,n in enumerate(names)]
o+=['.section __DATA,__const','.globl _sfb_count','_sfb_count: .long %d'%len(names)]
open(sys.argv[2],'w').write('\n'.join(o)+'\n')
