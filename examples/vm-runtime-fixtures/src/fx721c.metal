// 10.INIX-721: pointers chosen at run time between a buffer argument and a program-scope constant (a select, a phi in a loop, and a helper that returns a
// reference to either one, inlined). The translator keeps program-scope memory in a word array and buffers as 64-bit addresses, so such a pointer mixes the two.
// Each kernel writes what it read, so the Mac and Linux can be compared byte for byte. Compiled on the Mac by scripts/metal-linux/capture721.sh.
#include <metal_stdlib>
using namespace metal;
constant float4 kTable721[3] = {float4(1, 0, 0, 1), float4(0, 1, 0, 0.5), float4(0, 0, 1, 0.25)};
constant float kDefault721[4] = {0.25, 0.5, 0.75, 1.0};
struct Mat721 { float4 tint; float2 scale; uint flags; float pad; };
constant Mat721 kMat721[2] = {{float4(0.5, 0.25, 1, 1), float2(2, 3), 7, 0}, {float4(4, 3, 2, 1), float2(-1, 0.5), 9, 0}};

kernel void fx_as_sel(device float4 *o [[buffer(0)]], const device uint *sel [[buffer(1)]], constant float4 *tab [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    uint s = sel[i];
    constant float4 *t = (s & 1) ? tab : kTable721;
    o[i] = t[(s >> 1) % 3];
}

kernel void fx_as_phi(device float *o [[buffer(0)]], const device uint *sel [[buffer(1)]], constant float *d [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    uint s = sel[i];
    constant float *t = kDefault721;
    float acc = 0;
    for (uint j = 0; j < 4; j++) {
        acc = acc * 2 + t[j];
        if ((s >> j) & 1) t = d + (s & 3);
        else if (j == 2) t = kDefault721;
    }
    o[i] = acc;
}

static constant Mat721 &mat721(constant Mat721 *m, uint k) { if (k & 4) return m[k & 3]; return kMat721[k & 1]; }

kernel void fx_as_ref(device float4 *o [[buffer(0)]], const device uint *sel [[buffer(1)]], constant Mat721 *m [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    constant Mat721 &x = mat721(m, sel[i]);
    o[i] = x.tint * x.scale.x + float4(x.scale.y, float(x.flags & 15), 0, 1);
}

kernel void fx_as_copy(device Mat721 *o [[buffer(0)]], const device uint *sel [[buffer(1)]], constant Mat721 *m [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    Mat721 v = mat721(m, sel[i]);
    v.flags += i;
    o[i] = v;
}

struct VOut721 { float4 pos [[position]]; float2 uv; };
fragment float4 fx_as_frag(VOut721 in [[stage_in]], constant uint &sel [[buffer(1)]], constant Mat721 *m [[buffer(2)]]) {
    constant Mat721 &x = mat721(m, sel + uint(in.pos.x));
    return x.tint * in.uv.x;
}

// A sampler chosen at run time between constexpr samplers: by a select, and by a phi in a loop. The texture is 16x16 rgba8Unorm with random texels.
kernel void fx_smp_sel(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device uint *sel [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler a(filter::linear, address::repeat), b(filter::nearest, address::clamp_to_edge);
    sampler s = (sel[i] & 1) ? a : b;
    o[i] = t.sample(s, float2(i % 16, i / 16) / 12.0 - 0.17);
}

kernel void fx_smp_phi(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device uint *sel [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler a(filter::linear, address::repeat), b(filter::nearest, address::clamp_to_edge), c(filter::linear, address::mirrored_repeat);
    sampler s = a; float4 acc = 0;
    for (uint j = 0; j < 3; j++) { acc = acc * 0.5 + t.sample(s, float2(i % 16, j * 5) / 12.0 - 0.21); s = ((sel[i] >> j) & 1) ? b : c; }
    o[i] = acc;
}

// A sampler chosen at run time between a sampler argument (the plan's linear, clamp-to-edge sampler) and a constexpr sampler.
kernel void fx_smp_arg(texture2d<float> t [[texture(0)]], sampler rs [[sampler(0)]], device float4 *o [[buffer(0)]], const device uint *sel [[buffer(1)]],
                       uint i [[thread_position_in_grid]]) {
    constexpr sampler a(filter::nearest, address::repeat);
    sampler s = (sel[i] & 1) ? rs : a;
    o[i] = t.sample(s, float2(i % 16, i / 16) / 12.0 - 0.17);
}
