// 10.INIX-715: shader writes and read_write reads of sRGB textures (Vulkan has no sRGB storage images; the bridge emulates them).
#include <metal_stdlib>
using namespace metal;

// every 8-bit step of red, a coarser ramp of green and blue, alpha linear
kernel void srgb_write(texture2d<float, access::write> t [[texture(0)]], uint2 g [[thread_position_in_grid]])
{
    uint i = g.y * 16 + g.x;
    float r = float(i) / 255.0;
    t.write(float4(r, fract(r * 3.7), 1.0 - r, r), g);
}

// read_write: what a read returns (linear, decoded), and a write back of that value scaled
kernel void srgb_rw(texture2d<float, access::read_write> t [[texture(0)]], device float4 *out [[buffer(0)]], uint2 g [[thread_position_in_grid]])
{
    float4 v = t.read(g);
    out[g.y * 16 + g.x] = v;
    t.write(v * 0.5, g);
}
