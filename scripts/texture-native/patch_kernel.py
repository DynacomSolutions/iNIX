#!/usr/bin/env python3
"""patch_kernel.py IN.ispc OUT.ispc : the ISPC Texture Compressor kernel as Apple's arm64 build computes it (4.INIX-545b). Standard library only.

Apple's TextureConverter runs the ISPC BC7 encoder compiled with --opt=fast-math for NEON, where a division by a variable becomes a multiplication by Arm's FRECPE estimate refined by two
FRECPS steps, and a division by the constant 255 a multiplication by the float 1/255. The patch rewrites exactly the divisions that move bytes in the oracle (cmp-BC7-ispc: with all three
rules and an FMA target, avx2, the 10 896 bytes are equal; without any, 53 bytes differ):
  A  `/stats[14]` (covariance and means)   C  `(levels-1) / (Cxx*Cyy - Cxy*Cxy)` (both occurrences)   F  `/255f`
Other divisions are exact or power-of-two and are left alone. The FMA target matters too (build.sh uses avx2-i32x8)."""
import re, sys

RCP = '''inline float rcp_arm(float d)
{
    unsigned int32 b = intbits(d);
    int e = (b >> 23) & 255;
    unsigned int32 a = 256 + ((b & 0x7fffff) >> 15);
    a = a * 2 + 1;
    unsigned int32 r = (((unsigned int32)(1 << 19) / a) + 1) / 2;
    float x = floatbits((((unsigned int32)(253 - e)) << 23) | ((r - 256) << 15));
    x = x * (2.0f - d * x);
    x = x * (2.0f - d * x);
    return x;
}

'''
src = open(sys.argv[1]).read()
src = re.sub(r'/stats\[14\]', '*rcp_arm(stats[14])', src)
src = src.replace('float scale = (levels-1) / (Cxx*Cyy - Cxy*Cxy);', 'float scale = (levels-1) * rcp_arm(Cxx*Cyy - Cxy*Cxy);')
src = re.sub(r'/255f', '*0.003921569f', src)
i = src.index('inline float RCP(float x)')
open(sys.argv[2], 'w').write(src[:i] + RCP + src[i:])
