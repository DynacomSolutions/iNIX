// 4.INIX-617: measures Apple's simdgroup_matrix: which lane holds which elements, what the load and store arguments mean, and the arithmetic of multiply-accumulate on random tiles.
// Compiled on the Mac by scripts/metal-linux/capture617.sh; Linux runs the library the Mac built, kept in docs/research/artifacts/inix-617/libs.
#include <metal_stdlib>
using namespace metal;

// The two elements a lane holds, as thread_elements() reaches them.
#define LANE(T, m) (*(thread vec<T, 2> *)&(m))

// Every lane writes its index into its elements, so the stored tile shows the layout.
kernel void fx_mat_layout(device float *out [[buffer(0)]], device uint *info [[buffer(1)]], ushort lane [[thread_index_in_simdgroup]], ushort width [[threads_per_simdgroup]],
                          uint tid [[thread_index_in_threadgroup]]) {
    simdgroup_float8x8 m = make_filled_simdgroup_matrix<float, 8, 8>(-1.0f);
    LANE(float, m) = float2(lane * 2, lane * 2 + 1);
    simdgroup_store(m, out, 8);
    info[tid] = (uint(lane) << 16) | width;
}

// Row stride, origin and transpose, on load and on store. Each lane also reports its elements.
kernel void fx_mat_load(const device float *src [[buffer(0)]], device float *o1 [[buffer(1)]], device float *o2 [[buffer(2)]], device float *o3 [[buffer(3)]], device float *o4 [[buffer(4)]],
                        ushort lane [[thread_index_in_simdgroup]]) {
    simdgroup_float8x8 a, b;
    simdgroup_load(a, src, 16, ulong2(2, 3), false);
    simdgroup_load(b, src, 16, ulong2(2, 3), true);
    float2 x = LANE(float, a), y = LANE(float, b);
    o1[lane * 2] = x.x; o1[lane * 2 + 1] = x.y;
    o2[lane * 2] = y.x; o2[lane * 2 + 1] = y.y;
    simdgroup_store(a, o3, 16, ulong2(1, 2), false);
    simdgroup_store(b, o4, 16, ulong2(1, 2), true);
}

// Through threadgroup memory, as the blocked kernels do.
kernel void fx_mat_tg(const device float *src [[buffer(0)]], threadgroup float *t [[threadgroup(0)]], device float *out [[buffer(1)]]) {
    simdgroup_float8x8 a, b;
    simdgroup_load(a, src, 8);
    simdgroup_store(a, t, 8);
    simdgroup_barrier(mem_flags::mem_threadgroup);
    simdgroup_load(b, t, 8);
    simdgroup_store(b, out, 8);
}

// Random tiles with both signs; d = a * b + c. The tile is chosen by the threadgroup.
#define MMA(NAME, TA, MA, TB, MB)                                                                                                                                                    \
    kernel void NAME(const device TA *a [[buffer(0)]], const device TB *b [[buffer(1)]], const device float *c [[buffer(2)]], device float *d [[buffer(3)]], device float *e [[buffer(4)]], \
                     uint3 tg [[threadgroup_position_in_grid]]) {                                                                                                                    \
        uint t = tg.x * 64;                                                                                                                                                          \
        MA ma; MB mb; simdgroup_float8x8 mc, md, me;                                                                                                                                 \
        simdgroup_load(ma, a + t, 8); simdgroup_load(mb, b + t, 8); simdgroup_load(mc, c + t, 8);                                                                                    \
        LANE(TA, ma) = LANE(TA, ma) * TA(2) - TA(1);                                                                                                                                 \
        LANE(TB, mb) = LANE(TB, mb) * TB(2) - TB(1);                                                                                                                                 \
        LANE(float, mc) = LANE(float, mc) * 2.0f - 1.0f;                                                                                                                             \
        simdgroup_multiply_accumulate(md, ma, mb, mc);                                                                                                                               \
        simdgroup_store(md, d + t, 8);                                                                                                                                               \
        simdgroup_multiply(me, ma, mb);                                                                                                                                              \
        simdgroup_store(me, e + t, 8);                                                                                                                                               \
    }

MMA(fx_mma_ff, float, simdgroup_float8x8, float, simdgroup_float8x8)
MMA(fx_mma_hh, half, simdgroup_half8x8, half, simdgroup_half8x8)
MMA(fx_mma_hf, half, simdgroup_half8x8, float, simdgroup_float8x8)
MMA(fx_mma_fh, float, simdgroup_float8x8, half, simdgroup_half8x8)

// The arithmetic behind the near cases: what Apple's half and float functions return, under the default fast maths the corpus was built with. Every half bit pattern for
// the unary functions; random operands for the rest (the harness fills the inputs, the same on both sides).
kernel void fx_h16_fn(const device half *p [[buffer(0)]], device half *o0 [[buffer(1)]], device half *o1 [[buffer(2)]], device half *o2 [[buffer(3)]], device half *o3 [[buffer(4)]],
                      device half *o4 [[buffer(5)]], device half *o5 [[buffer(6)]], device half *o6 [[buffer(7)]], device half *o7 [[buffer(8)]], device half *o8 [[buffer(9)]],
                      device half *o9 [[buffer(10)]], device half *o10 [[buffer(11)]], uint i [[thread_position_in_grid]]) {
    half x = as_type<half>(ushort(i));
    o0[i] = exp(x); o1[i] = exp2(x); o2[i] = log(x); o3[i] = log2(x); o4[i] = sqrt(x); o5[i] = rsqrt(x);
    o6[i] = sin(x); o7[i] = cos(x); o8[i] = 1.0h / x; o9[i] = pow(x, p[0]); o10[i] = tan(x);
}

kernel void fx_h16_ops(const device half *a [[buffer(0)]], const device half *b [[buffer(1)]], const device half *c [[buffer(2)]], device half *o0 [[buffer(3)]],
                       device half *o1 [[buffer(4)]], device half *o2 [[buffer(5)]], device half *o3 [[buffer(6)]], device half *o4 [[buffer(7)]], device half *o5 [[buffer(8)]],
                       uint i [[thread_position_in_grid]]) {
    half x = a[i] * 2.0h - 1.0h, y = b[i] * 2.0h - 1.0h, z = c[i];
    o0[i] = mix(x, y, z);
    o1[i] = x * y + z;
    o2[i] = x / (y + 1.5h);
    uint j = (i / 3) * 3;
    o3[i] = dot(half3(a[j], a[j + 1], a[j + 2]), half3(b[j], b[j + 1], b[j + 2]) * 2.0h - 1.0h);
    o4[i] = smoothstep(0.2h, 0.8h, z);
    o5[i] = x * y - z * a[i ^ 1];
}

kernel void fx_f32_fn(const device float *a [[buffer(0)]], const device float *b [[buffer(1)]], const device float *c [[buffer(2)]], device float *o0 [[buffer(3)]],
                      device float *o1 [[buffer(4)]], device float *o2 [[buffer(5)]], device float *o3 [[buffer(6)]], device float *o4 [[buffer(7)]], device float *o5 [[buffer(8)]],
                      device float *o6 [[buffer(9)]], device float *o7 [[buffer(10)]], device float *o8 [[buffer(11)]], device float *o9 [[buffer(12)]], device float *o10 [[buffer(13)]],
                      device float *o11 [[buffer(14)]], device float *o12 [[buffer(15)]], device float *o13 [[buffer(16)]], uint i [[thread_position_in_grid]]) {
    float x = a[i] * 20.0f - 10.0f, y = b[i] * 2.0f - 1.0f, z = c[i];
    o0[i] = exp(x); o1[i] = exp2(x); o2[i] = log(a[i]); o3[i] = log2(a[i]); o4[i] = sqrt(a[i]); o5[i] = rsqrt(a[i]);
    o6[i] = sin(x); o7[i] = cos(x); o8[i] = 1.0f / x; o9[i] = pow(a[i], b[i] * 3.0f);
    o10[i] = mix(x, y, z); o11[i] = x * y + z; o12[i] = y / (z + 0.5f);
    uint j = (i / 3) * 3;
    o13[i] = dot(float3(a[j], a[j + 1], a[j + 2]), float3(b[j], b[j + 1], b[j + 2]) * 2.0f - 1.0f);
}
