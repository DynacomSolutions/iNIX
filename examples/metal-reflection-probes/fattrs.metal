#include <metal_stdlib>
using namespace metal;
struct FIn { float4 position [[position]]; float2 uv; float flatv [[flat]]; float3 nop [[no_perspective]]; float2 cd [[centroid_perspective]]; float sm [[sample_perspective]]; float3 cnp [[center_no_perspective]]; };
struct FOut { float4 c0 [[color(0)]]; half4 c1 [[color(1)]]; float d [[depth(any)]]; uint m [[sample_mask]]; };
fragment FOut f_in(FIn in [[stage_in]], bool ff [[front_facing]], uint sid [[sample_id]], uint sm [[sample_mask]], uint pid [[primitive_id]], float4 fb [[color(0)]], uint layer [[render_target_array_index]], uint vp [[viewport_array_index]]) { FOut o; o.c0 = in.position + fb; o.c1 = half4(in.uv.x); o.d = 0; o.m = sm + sid + pid + layer + vp + ff; return o; }
fragment float4 f_pc(float2 pc [[point_coord]], float3 bary [[barycentric_coord]], float4 pos [[position]]) { return float4(pc, bary.x, pos.x); }
fragment half4 f_half(float4 pos [[position]]) { return half4(1); }
fragment void f_void(float4 pos [[position]], texture2d<float, access::write> t [[texture(0)]]) { t.write(1, uint2(pos.xy)); }
