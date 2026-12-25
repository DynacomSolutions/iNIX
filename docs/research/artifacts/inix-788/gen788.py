#!/usr/bin/env python3
"""10.INIX-788: write gen788.c, 4000 small distinct functions and a table of them (new code for qemu to translate).
   python3 -I gen788.py OUTDIR"""
import sys
d = sys.argv[1]; K = 4000
with open(d + '/gen788.c', 'w') as f:
    f.write('#include <stdint.h>\n')
    for i in range(K):
        f.write(f'__attribute__((noinline)) uint64_t g{i}(uint64_t x){{ x = x*{i*2+3}u + {i}u; if (x & {1<<(i%13)}u) x ^= x>>{i%7+1}; else x += {i*7}u; x = (x<<3)|(x>>61); if (x%{i%11+2}u==1) x-= {i}u; return x; }}\n')
    f.write('typedef uint64_t (*gf)(uint64_t);\nconst gf gtab[%d]={%s};\nconst int gcount=%d;\n' % (K, ','.join(f'g{i}' for i in range(K)), K))
