#include <metal_stdlib>
using namespace metal;
struct VIn { float4 pos [[attribute(0)]]; float2 uv [[attribute(1)]]; half4 col [[attribute(2)]]; uint idx [[attribute(3)]]; };
struct VOut { float4 position [[position]]; float2 uv; float4 col; float ps [[point_size]]; float cd [[clip_distance]][2]; uint layer [[render_target_array_index]]; uint vp [[viewport_array_index]]; };
vertex VOut v_in(VIn in [[stage_in]], uint iid [[instance_id]], uint vid [[vertex_id]], uint bv [[base_vertex]], uint bi [[base_instance]]) { VOut o; o.position = in.pos; o.uv = in.uv; o.col = float4(in.col) + iid + vid + bv + bi; o.ps = 1; o.cd[0] = 0; o.cd[1] = 0; o.layer = 0; o.vp = 0; return o; }
vertex float4 v_plain(uint vid [[vertex_id]], uint iid [[instance_id]]) { return float4(vid, iid, 0, 1); }
struct VF { float4 p [[position]]; float flatv [[flat]]; float3 nop [[no_perspective]]; float3 cen [[center_no_perspective]]; float2 cd [[centroid_perspective]]; float sm [[sample_perspective]]; };
vertex VF v_interp(uint vid [[vertex_id]]) { VF o; o.p = float4(vid); o.flatv = 1; o.nop = 1; o.cen = 1; o.cd = 1; o.sm = 1; return o; }
