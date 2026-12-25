// 4.INIX-611: what the public corpus translates but its gate cannot drive (the llama.cpp and MLX kernels need real parameters), each with a result that does not depend on the
// simdgroup width. Compiled on the Mac by scripts/metal-linux/capture611.sh; the library it builds is kept in docs/research/artifacts/inix-611/libs.
#include <metal_stdlib>
using namespace metal;

// One bit per operation, all set when the operation agrees with the simdgroup's own indices.
kernel void fx_simd(device uint *out [[buffer(0)]], uint2 pos [[thread_position_in_grid]], uint si [[thread_index_in_simdgroup]]) {
    uint n = simd_sum(1u), r = 0, x = si ^ 1;
    // every lane runs every shuffle (a lane that skips one makes its value undefined for the others)
    uint sx = simd_shuffle_xor(si, ushort(1)), sd = simd_shuffle_down(si, ushort(1)), su = simd_shuffle_up(si, ushort(1));
    r |= uint(simd_max(si) == n - 1) << 0;
    r |= uint(simd_min(si) == 0) << 1;
    r |= uint(simd_prefix_inclusive_sum(1u) == si + 1) << 2;
    r |= uint(simd_prefix_exclusive_sum(1u) == si) << 3;
    r |= uint(x >= n || sx == x) << 4;
    r |= uint(si + 1 >= n || sd == si + 1) << 5;
    r |= uint(si == 0 || su == si - 1) << 6;
    r |= uint(simd_shuffle(si, ushort(0)) == 0) << 7;
    r |= uint(simd_broadcast_first(si) == 0) << 8;
    r |= uint(simd_sum(1.0f) == float(n)) << 9;
    r |= uint(simd_max(float(si)) == float(n - 1)) << 10;
    r |= uint(simd_prefix_inclusive_sum(float(1)) == float(si + 1)) << 11;
    r |= uint(simd_sum(int(si)) == int(n * (n - 1) / 2)) << 12;
    r |= uint(simd_and(0xFFu) == 0xFFu) << 13;
    r |= uint(simd_or(1u << min(si, 31u)) != 0) << 14;
    out[pos.y * 32 + pos.x] = r;
}

kernel void fx_atomic(device atomic_uint *a [[buffer(0)]], device atomic_int *b [[buffer(1)]], threadgroup atomic_uint *t [[threadgroup(0)]], device uint *out [[buffer(2)]],
                      uint tid [[thread_index_in_threadgroup]], uint2 pos [[thread_position_in_grid]]) {
    atomic_fetch_add_explicit(&a[0], 1u, memory_order_relaxed);
    atomic_fetch_add_explicit(&a[1], tid, memory_order_relaxed);
    atomic_fetch_sub_explicit(&a[2], 1u, memory_order_relaxed);
    atomic_fetch_max_explicit(&a[3], pos.x * 100 + pos.y, memory_order_relaxed);
    atomic_fetch_min_explicit(&a[4], pos.x * 100 + pos.y + 7, memory_order_relaxed);
    atomic_fetch_and_explicit(&a[5], ~(1u << (tid & 31)), memory_order_relaxed);
    atomic_fetch_or_explicit(&a[6], 1u << (tid & 31), memory_order_relaxed);
    atomic_fetch_xor_explicit(&a[7], 1u << (tid & 7), memory_order_relaxed);
    atomic_fetch_max_explicit(&b[0], int(tid) - 40, memory_order_relaxed);
    atomic_fetch_min_explicit(&b[1], int(tid) - 40, memory_order_relaxed);
    uint e = atomic_load_explicit(&a[8], memory_order_relaxed);
    while (!atomic_compare_exchange_weak_explicit(&a[8], &e, e + 3, memory_order_relaxed, memory_order_relaxed)) {}
    atomic_store_explicit(&t[tid], tid + 1, memory_order_relaxed);
    if (tid == 0) atomic_store_explicit(&t[64], 0u, memory_order_relaxed);   // threadgroup memory starts undefined
    threadgroup_barrier(mem_flags::mem_threadgroup);
    atomic_fetch_add_explicit(&t[64], tid, memory_order_relaxed);
    threadgroup_barrier(mem_flags::mem_threadgroup);
    out[pos.y * 32 + pos.x] = atomic_load_explicit(&t[63 - tid], memory_order_relaxed) + atomic_load_explicit(&t[64], memory_order_relaxed);
}

// bfloat16: arithmetic, conversions both ways and the raw bits, on random floats.
kernel void fx_bfloat(device const float *in [[buffer(0)]], device ushort *out [[buffer(1)]], device float *back [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    bfloat a = bfloat(in[2 * i] * 300.0f), b = bfloat(in[2 * i + 1] + 0.001f);
    out[6 * i] = as_type<ushort>(a); out[6 * i + 1] = as_type<ushort>(a + b); out[6 * i + 2] = as_type<ushort>(a - b);
    out[6 * i + 3] = as_type<ushort>(a * b); out[6 * i + 4] = as_type<ushort>(a / b); out[6 * i + 5] = as_type<ushort>(bfloat(i));
    back[2 * i] = float(a); back[2 * i + 1] = float(as_type<bfloat>(ushort(i * 77)));
}

static uint collatz(uint x, uint limit) {          // a loop with two exits and a switch inside
    uint steps = 0;
    for (;;) {
        if (x <= 1) return steps;
        if (steps >= limit) return 1000 + x % 7;
        switch (x % 4) {
        case 0: x /= 4; steps += 2; continue;
        case 2: x /= 2; break;
        case 3: x = 3 * x + 1; steps += 1; [[fallthrough]];
        default: x = x / 2 + (x & 1); break;
        }
        steps += 1;
    }
}
constant uint table[8] = {3, 1, 4, 1, 5, 9, 2, 6};
constant uchar bytes[6] = {200, 201, 202, 203, 204, 205};
struct pair { float a; uint b; ushort c; uchar d; };

kernel void fx_flow(device const uint *in [[buffer(0)]], device uint *out [[buffer(1)]], device pair *ps [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    uint x = in[i] & 0xFFFF, r = collatz(x, 40 + (x & 15));
    bool odd = x & 1, big = x > 1000, even4 = (x & 3) == 0;
    if (odd || big || even4) r += table[x & 7]; else r ^= bytes[x % 6];
    if ((odd && big) || (!odd && even4)) { for (uint k = 0; k < (x & 3); k++) { if (k == 2) break; r += k; } }
    pair p = ps[i & 63]; p.b += r; p.c += ushort(i); p.d ^= uchar(r);
    if (i < 64) ps[64 + i] = p;   // one writer per element
    out[i] = r;
}

// Bytes of one threadgroup word written by different threads, each sees all of them after the barrier.
kernel void fx_subword(threadgroup uchar *b [[threadgroup(0)]], threadgroup ushort *h [[threadgroup(1)]], device uint *out [[buffer(0)]],
                       uint tid [[thread_index_in_threadgroup]], uint2 pos [[thread_position_in_grid]]) {
    b[tid] = uchar(tid * 3 + 1); h[tid] = ushort(tid * 500 + 2);
    threadgroup_barrier(mem_flags::mem_threadgroup);
    out[pos.y * 32 + pos.x] = uint(b[63 - tid]) * 65536 + h[(tid + 1) % 64];
}
