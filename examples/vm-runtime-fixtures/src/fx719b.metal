// 10.INIX-719: render fixtures for multisampling and indirect draws. The vertex function makes a rotated quad from the vertex id (a triangle strip of 4), so its edges
// cross pixels at many sample positions; the fragment functions write constant colours, so the result depends only on which samples are covered and on the resolve.
#include <metal_stdlib>
using namespace metal;

struct VO719 { float4 pos [[position]]; };

constant float2 corners719[4] = { float2(-0.8125f, -0.546875f), float2(0.609375f, -0.859375f), float2(-0.609375f, 0.859375f), float2(0.8125f, 0.546875f) };

vertex VO719 vs719(uint vid [[vertex_id]]) {
    VO719 o; o.pos = float4(corners719[vid & 3], 0.375f, 1.0f); return o;
}

vertex VO719 vs719_far(uint vid [[vertex_id]]) {   // the same quad, mirrored, further away
    VO719 o; o.pos = float4(-corners719[vid & 3].x, corners719[vid & 3].y, 0.625f, 1.0f); return o;
}

fragment float4 fs719(VO719 in [[stage_in]]) { return float4(0.25f, 0.5f, 0.75f, 1.0f); }

fragment float4 fs719_odd(VO719 in [[stage_in]]) { return float4(0.2f, 0.6f, 0.9f, 0.3f); }   // values a unorm8 resolve has to round

// per-sample shading: each sample its own colour, so the resolve averages different values
fragment float4 fs719_sample(VO719 in [[stage_in]], uint s [[sample_id]]) { return float4(0.1f + 0.2f * float(s), 0.9f - 0.15f * float(s), float(s & 1), 1.0f); }

// a colour output whose index is a function constant (CoreRE's fsLinearizedDepthAsColor*): only the attachment it names is written
constant int fc_rt [[function_constant(0)]];
constant int rt_ix = is_function_constant_defined(fc_rt) ? fc_rt : 0;
struct FO719 { float4 c [[color(rt_ix)]]; };
fragment FO719 fs719_fcidx(VO719 in [[stage_in]]) { return { float4(0.2f, 0.6f, 0.9f, 0.3f) }; }

// programmable blending that reads attachment 1 as well as attachment 0
struct FB719 { float4 a [[color(0)]]; float4 b [[color(1)]]; };
fragment FB719 fs719_read1(VO719 in [[stage_in]], float4 a [[color(0)]], float4 b [[color(1)]]) { return { b * 0.5f + float4(0.25f), a + float4(0.125f) }; }
